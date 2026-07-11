"""
Rotas de páginas públicas do UseBusao.

Renderiza as páginas do frontend: home (com busca, favoritos e rotas populares),
detalhes de empresa, detalhes de rota com tabela de horários, e listagem geral.
"""

import re
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils import state_store
from app.utils.timeutils import utcnow

from ..config import get_settings
from ..database import get_db
from ..models import Empresa, EventoEspecial, HorarioEspecial, Rota, VotoDesign
from ..services.conteudo_rota import gerar_conteudo_rota
from ..services.estatisticas import get_rotas_populares, registrar_acesso
from ..utils.erro_log import registrar_erro
from ..utils.notificacoes import notificar_cc


def _parse_observacoes(obs_text: str | None) -> list[dict]:
    """Parse observacoes text into structured items with sigla and descricao."""
    if not obs_text:
        return []

    # Replace HTML tags with newlines
    cleaned = re.sub(r"<br\s*/?>", "\n", obs_text)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)

    # Split on newlines or pipe separators
    lines = re.split(r"\n|\s*\|\s*", cleaned)

    items = []
    for line in lines:
        line = line.strip()
        if not line or len(line) < 3:
            continue
        # Try to split SIGLA: description (sigla is uppercase letters/numbers/slashes/dots)
        match = re.match(r"^([A-ZÀ-Ú0-9][A-ZÀ-Ú0-9/.\-\s]{1,30}?)\s*:\s+(.+)", line)
        if match:
            items.append(
                {
                    "sigla": match.group(1).strip(),
                    "descricao": match.group(2).strip(),
                }
            )
        else:
            items.append({"sigla": None, "descricao": line})

    return items


def _build_legendas(observacoes_lista: list[dict], horarios_tabela: dict) -> dict[str, str]:
    """Build a nota-to-description lookup from observacoes and schedule notas."""
    all_notas: set[str] = set()
    for dir_key in ("dir1", "dir2"):
        for periodo in ("uteis", "sabado", "domingo"):
            for entry in horarios_tabela[dir_key][periodo]:
                if entry.get("nota"):
                    all_notas.add(entry["nota"])

    if not all_notas or not observacoes_lista:
        return {}

    legendas: dict[str, str] = {}
    for nota in all_notas:
        nota_upper = nota.strip().upper()
        for item in observacoes_lista:
            if not item.get("sigla"):
                continue
            sigla_upper = item["sigla"].upper()
            if nota_upper == sigla_upper or nota_upper in sigla_upper or sigla_upper in nota_upper:
                legendas[nota] = item["descricao"]
                break

    return legendas


def _agrupar_horarios_tabela(horarios, rota=None):
    """
    Agrupa horários por direção e período (úteis/sábado/domingo).

    Detecta automaticamente os nomes das direções a partir das observações.
    Se 'rota' for fornecido, tenta usar origem/destino para nomear as direções
    caso elas sejam genéricas (ex: "Saída da Cidade").

    Returns dict with structure:
    {
        "direcoes": ["Saída da Cidade", "Saída do Trevo"],
        "dir1": {"nome": "Saída Tejuco", "uteis": [...], "sabado": [...], "domingo": [...]},
        "dir2": {"nome": "Saída Alto das Águas", "uteis": [...], "sabado": [...], "domingo": [...]}
    }
    """
    # Collect all unique direction names from observacao
    direcoes_encontradas = set()
    for h in horarios:
        if h.observacao:
            direcoes_encontradas.add(h.observacao.strip())

    # Order directions: origem=dir1, destino=dir2 (matching PDF left/right sides)
    direcoes_lista = []
    if rota and rota.origem and rota.destino:
        dir1_name = None
        dir2_name = None
        for d in direcoes_encontradas:
            d_upper = d.upper()
            if rota.origem.upper() in d_upper:
                dir1_name = d
            elif rota.destino.upper() in d_upper:
                dir2_name = d
        if dir1_name and dir2_name:
            direcoes_lista = [dir1_name, dir2_name]
        elif dir1_name:
            # Only origem found, put remaining as dir2
            others = [d for d in direcoes_encontradas if d != dir1_name]
            direcoes_lista = [dir1_name, others[0] if others else ""]
        elif dir2_name:
            others = [d for d in direcoes_encontradas if d != dir2_name]
            direcoes_lista = [others[0] if others else "", dir2_name]

    if not direcoes_lista:
        direcoes_lista = list(direcoes_encontradas)[:2] if direcoes_encontradas else []

    # If no directions found, use defaults
    if not direcoes_lista:
        direcoes_lista = ["Saída da Cidade", "Saída do Trevo"]
    elif len(direcoes_lista) == 1:
        direcoes_lista.append("")

    # Ensure we have at most 2 directions
    direcoes_lista = direcoes_lista[:2]

    # Determine visual names for directions
    nome_visual_dir1 = direcoes_lista[0] if direcoes_lista else ""
    nome_visual_dir2 = direcoes_lista[1] if len(direcoes_lista) > 1 else ""

    # Override generic names if we have route info
    genericos = ["Saída da Cidade", "Saída do Trevo", "Direção 1", "Direção 2"]
    if rota and rota.origem and rota.destino:
        if not nome_visual_dir1 or any(g in nome_visual_dir1 for g in genericos):
            nome_visual_dir1 = f"Saída {rota.origem}"
        if not nome_visual_dir2 or any(g in nome_visual_dir2 for g in genericos):
            nome_visual_dir2 = f"Saída {rota.destino}"

    resultado = {
        "direcoes": direcoes_lista,
        "dir1": {"nome": nome_visual_dir1, "uteis": [], "sabado": [], "domingo": []},
        "dir2": {"nome": nome_visual_dir2, "uteis": [], "sabado": [], "domingo": []},
    }

    for h in sorted(horarios, key=lambda x: x.hora):
        # Determine direction based on observacao field
        obs = (h.observacao or "").strip()

        if obs == direcoes_lista[0]:
            direcao = "dir1"
        elif len(direcoes_lista) > 1 and obs == direcoes_lista[1]:
            direcao = "dir2"
        else:
            # Default to first direction
            direcao = "dir1"

        # Determine period based on day of week
        if h.dia_semana in [0, 1, 2, 3, 4]:  # Mon-Fri
            periodo = "uteis"
        elif h.dia_semana == 5:  # Saturday
            periodo = "sabado"
        else:  # Sunday/Holiday
            periodo = "domingo"

        hora_str = h.hora.strftime("%H:%M") if hasattr(h.hora, "strftime") else str(h.hora)[:5]
        nota = getattr(h, "nota", None)

        entry = {"hora": hora_str, "nota": nota}

        # Avoid duplicates (check by hora + nota to keep entries with different notes)
        if not any(
            e["hora"] == hora_str and e["nota"] == nota for e in resultado[direcao][periodo]
        ):
            resultado[direcao][periodo].append(entry)

    # Sort each list by hora
    for direcao in ["dir1", "dir2"]:
        for periodo in ["uteis", "sabado", "domingo"]:
            resultado[direcao][periodo].sort(key=lambda e: e["hora"])

    return resultado


def _build_rota_jsonld(rota, empresa, conteudo: dict) -> list[dict]:
    """Monta os objetos JSON-LD da página de rota (BreadcrumbList + FAQPage).

    Retorna uma lista de dicts prontos para serializar com ``| tojson`` no template.
    """
    base = get_settings().site_base_url.rstrip("/")
    dados: list[dict] = [
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Início", "item": f"{base}/"},
                {
                    "@type": "ListItem",
                    "position": 2,
                    "name": empresa.nome,
                    "item": f"{base}/rotas?viacao={empresa.slug}",
                },
                {
                    "@type": "ListItem",
                    "position": 3,
                    "name": f"Linha {rota.numero} - {rota.nome}",
                    "item": f"{base}/rota/{rota.slug}",
                },
            ],
        }
    ]
    faq = conteudo.get("faq") if conteudo else None
    if faq:
        dados.append(
            {
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": item["pergunta"],
                        "acceptedAnswer": {"@type": "Answer", "text": item["resposta"]},
                    }
                    for item in faq
                ],
            }
        )
    return dados


def _agrupar_horarios_evento_tabela(horarios, rota=None):
    """
    Agrupa horários especiais por direção em lista única (todos os dias do evento).
    """
    base = _agrupar_horarios_tabela(horarios, rota)
    resultado = {
        "direcoes": base["direcoes"],
        "dir1": {"nome": base["dir1"]["nome"], "todos": []},
        "dir2": {"nome": base["dir2"]["nome"], "todos": []},
    }

    for direcao in ("dir1", "dir2"):
        seen: set[str] = set()
        for periodo in ("uteis", "sabado", "domingo"):
            for entry in base[direcao][periodo]:
                key = f"{entry['hora']}|{entry.get('nota') or ''}"
                if key in seen:
                    continue
                seen.add(key)
                resultado[direcao]["todos"].append(entry)

    return resultado


router = APIRouter()

# Setup templates (templates/ is inside app/)
app_path = Path(__file__).parent.parent
templates = Jinja2Templates(directory=app_path / "templates")

# Cache busting: timestamp gerado ao iniciar o app (muda a cada deploy/restart)
templates.env.globals["cache_v"] = str(int(time.time()))

# Site key pública do Turnstile, disponível em todos os templates (anti-bot).
templates.env.globals["turnstile_site_key"] = get_settings().turnstile_site_key


# Paleta dos badges de número de linha — cores fortes com texto branco (contraste AA),
# atribuídas por linha (hash estável do número), alternando. Sem marrom.
LINE_COLORS = ["#D6336C", "#6A4BD1", "#00805B", "#1971C2", "#E03131", "#0B7285"]


def cor_linha(numero: str | None) -> str:
    """Retorna uma cor estável para o badge da linha a partir do número."""
    if not numero:
        return LINE_COLORS[0]
    idx = sum(ord(c) for c in str(numero)) % len(LINE_COLORS)
    return LINE_COLORS[idx]


templates.env.globals["cor_linha"] = cor_linha


@router.get("/", response_class=HTMLResponse)
async def home(
    request: Request,
    db: AsyncSession = Depends(get_db),
    source: str | None = Query(None),
    origem: str | None = Query(None),
    ref: str | None = Query(None),
    utm_source: str | None = Query(None),
):
    """Home page with search, favorites, popular routes and companies."""
    # Tracking
    tracking_source = source or origem or ref or utm_source
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    await registrar_acesso(
        db, rota_id=None, ip=client_ip, user_agent=user_agent, origem=tracking_source
    )

    # Get companies with route count efficiently
    query = (
        select(Empresa, func.count(Rota.id).label("rotas_count"))
        .outerjoin(Rota, and_(Rota.empresa_id == Empresa.id, Rota.ativa == True))
        .where(Empresa.ativa == True)
        .group_by(Empresa.id)
        .order_by(Empresa.nome)
    )
    result = await db.execute(query)
    rows = result.all()

    empresas_data = []
    for row in rows:
        empresa = row[0]
        rotas_count = row[1]

        empresas_data.append(
            {
                "id": empresa.id,
                "nome": empresa.nome,
                "slug": empresa.slug,
                "rotas_count": rotas_count,
                "ultima_atualizacao": empresa.ultima_atualizacao,
            }
        )

    # Get popular routes (based on real access count)
    rotas_populares = await get_rotas_populares(db, limit=5, days=30)

    # Eventos especiais ativos para destaque na home
    from datetime import date as date_cls
    from datetime import timedelta

    hoje = date_cls.today()
    amanha = hoje + timedelta(days=1)
    eventos_ativos = (
        (
            await db.execute(
                select(EventoEspecial)
                .where(
                    EventoEspecial.ativo == True,
                    EventoEspecial.data_inicio <= amanha,
                    EventoEspecial.data_fim >= hoje,
                )
                .order_by(EventoEspecial.data_inicio.asc())
            )
        )
        .scalars()
        .all()
    )

    # Uma única query para todos os eventos ativos (evita N+1 por evento);
    # o agrupamento por evento e o limite de 12 rotas são feitos em Python.
    rotas_por_evento: dict[int, list] = {}
    if eventos_ativos:
        todas_rotas_eventos = (
            await db.execute(
                select(
                    HorarioEspecial.evento_id,
                    Rota.id,
                    Rota.slug,
                    Rota.numero,
                    Rota.nome,
                    Empresa.nome.label("empresa_nome"),
                    func.count(HorarioEspecial.id).label("horarios_count"),
                )
                .join(Rota, HorarioEspecial.rota_id == Rota.id)
                .join(Empresa, Rota.empresa_id == Empresa.id)
                .where(
                    HorarioEspecial.evento_id.in_([e.id for e in eventos_ativos]),
                    Rota.ativa == True,
                )
                .group_by(
                    HorarioEspecial.evento_id,
                    Rota.id,
                    Rota.slug,
                    Rota.numero,
                    Rota.nome,
                    Empresa.nome,
                )
                .order_by(Rota.numero, Rota.nome)
            )
        ).all()
        for linha in todas_rotas_eventos:
            rotas_por_evento.setdefault(linha[0], []).append(linha[1:])

    eventos_especiais_home = []
    for evento in eventos_ativos:
        todas_rotas = rotas_por_evento.get(evento.id, [])
        if not todas_rotas:
            continue

        total_rotas_impactadas = len(todas_rotas)
        rotas_evento_rows = todas_rotas[:12]

        pre_evento = hoje < evento.data_inicio

        rotas_resumo = [numero for _, _slug, numero, *_ in rotas_evento_rows[:8]]
        rotas_resumo_texto = ", ".join(rotas_resumo)
        rotas_restantes = max(total_rotas_impactadas - len(rotas_resumo), 0)
        if rotas_restantes:
            rotas_resumo_texto += f" e mais {rotas_restantes}"

        eventos_especiais_home.append(
            {
                "evento": evento,
                "pre_evento": pre_evento,
                "total_rotas_impactadas": total_rotas_impactadas,
                "rotas_resumo_texto": rotas_resumo_texto,
                "rotas": [
                    {
                        "id": rota_id,
                        "slug": rota_slug,
                        "numero": numero,
                        "nome": nome,
                        "empresa_nome": empresa_nome,
                        "horarios_count": horarios_count,
                    }
                    for rota_id, rota_slug, numero, nome, empresa_nome, horarios_count in rotas_evento_rows
                ],
            }
        )

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "request": request,
            "empresas": empresas_data,
            "rotas_populares": rotas_populares,
            "eventos_especiais_home": eventos_especiais_home,
            "page_title": "usebusao.com - Horários de Ônibus",
        },
    )


@router.get("/empresa/{slug}", response_class=HTMLResponse)
async def empresa_page(request: Request, slug: str, db: AsyncSession = Depends(get_db)):
    """Página de empresa foi consolidada em /rotas com filtro por viação (redesign v2)."""
    empresa = (
        await db.execute(select(Empresa.id).where(Empresa.slug == slug))
    ).scalar_one_or_none()
    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")
    return RedirectResponse(url=f"/rotas?viacao={slug}", status_code=301)


@router.get("/rota/{rota_slug}", response_class=HTMLResponse)
async def rota_page(request: Request, rota_slug: str, db: AsyncSession = Depends(get_db)):
    """Route details page with schedules."""
    # Try to find by slug first
    query = (
        select(Rota)
        .options(selectinload(Rota.empresa), selectinload(Rota.horarios))
        .where(Rota.slug == rota_slug)
    )
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    # Fallback: if numeric, look up by ID and redirect 301 to slug URL
    if not rota and rota_slug.isdigit():
        result = await db.execute(
            select(Rota)
            .options(selectinload(Rota.empresa), selectinload(Rota.horarios))
            .where(Rota.id == int(rota_slug))
        )
        rota = result.scalar_one_or_none()
        if rota:
            return RedirectResponse(url=f"/rota/{rota.slug}", status_code=301)

    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    # Register access for statistics
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    await registrar_acesso(db, rota.id, client_ip, user_agent)

    # Group schedules by direction and period (new structure)
    horarios_tabela = _agrupar_horarios_tabela(rota.horarios, rota)

    # Calculate max rows needed for table display
    max_linhas = max(
        len(horarios_tabela["dir1"]["uteis"]),
        len(horarios_tabela["dir1"]["sabado"]),
        len(horarios_tabela["dir1"]["domingo"]),
        len(horarios_tabela["dir2"]["uteis"]),
        len(horarios_tabela["dir2"]["sabado"]),
        len(horarios_tabela["dir2"]["domingo"]),
        1,  # At least 1 row
    )

    # Fetch related routes (same origin or destination)
    # Matches if origin matches origin/dest OR dest matches origin/dest
    rotas_relacionadas: list[Rota] = []
    if rota.origem or rota.destino:
        conditions = []
        if rota.origem:
            conditions.append(Rota.origem == rota.origem)
            conditions.append(Rota.destino == rota.origem)
        if rota.destino:
            conditions.append(Rota.origem == rota.destino)
            conditions.append(Rota.destino == rota.destino)

        if conditions:
            rel_query = (
                select(Rota)
                .where(Rota.id != rota.id)
                .where(Rota.ativa == True)
                .where(or_(*conditions))
                .order_by(func.random())  # Randomize suggestions
                .limit(6)
            )
            rel_result = await db.execute(rel_query)
            rotas_relacionadas = rel_result.scalars().all()

    observacoes_lista = _parse_observacoes(rota.observacoes)
    legendas = _build_legendas(observacoes_lista, horarios_tabela)

    # Conteúdo textual único (SEO): texto "Sobre a linha" + FAQ derivados dos dados.
    conteudo_rota = gerar_conteudo_rota(rota, horarios_tabela)
    structured_data = _build_rota_jsonld(rota, rota.empresa, conteudo_rota)

    # Verificar evento especial ativo para esta rota
    from datetime import date as date_cls
    from datetime import timedelta

    hoje = date_cls.today()
    amanha = hoje + timedelta(days=1)
    evento_query = (
        select(EventoEspecial)
        .join(HorarioEspecial, HorarioEspecial.evento_id == EventoEspecial.id)
        .where(
            HorarioEspecial.rota_id == rota.id,
            EventoEspecial.ativo == True,
            EventoEspecial.data_inicio <= amanha,
            EventoEspecial.data_fim >= hoje,
        )
        .limit(1)
    )
    evento_result = await db.execute(evento_query)
    evento_ativo = evento_result.scalar_one_or_none()
    evento_pre_inicio = bool(evento_ativo and hoje < evento_ativo.data_inicio)

    horarios_especiais_tabela = None
    max_linhas_especial = 1
    if evento_ativo:
        especiais_query = select(HorarioEspecial).where(
            HorarioEspecial.evento_id == evento_ativo.id,
            HorarioEspecial.rota_id == rota.id,
        )
        especiais_result = await db.execute(especiais_query)
        especiais = especiais_result.scalars().all()
        horarios_especiais_tabela = _agrupar_horarios_evento_tabela(especiais, rota)
        max_linhas_especial = max(
            len(horarios_especiais_tabela["dir1"]["todos"]),
            len(horarios_especiais_tabela["dir2"]["todos"]),
            1,
        )

    # Tipo do dia atual (fuso de São Paulo) para o seletor de dia abrir no dia certo.
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo as _ZoneInfo

    _weekday = _dt.now(_ZoneInfo("America/Sao_Paulo")).weekday()  # 0=seg .. 6=dom
    dia_tipo_hoje = "sabado" if _weekday == 5 else "domingo" if _weekday == 6 else "uteis"

    return templates.TemplateResponse(
        request,
        "rota.html",
        {
            "request": request,
            "rota": rota,
            "empresa": rota.empresa,
            "horarios_tabela": horarios_tabela,
            "max_linhas": max_linhas,
            "rotas_relacionadas": rotas_relacionadas,
            "observacoes_lista": observacoes_lista,
            "legendas": legendas,
            "evento_ativo": evento_ativo,
            "evento_pre_inicio": evento_pre_inicio,
            "horarios_especiais_tabela": horarios_especiais_tabela,
            "max_linhas_especial": max_linhas_especial,
            "dia_tipo_hoje": dia_tipo_hoje,
            "conteudo_rota": conteudo_rota,
            "structured_data": structured_data,
            "page_title": f"Rota {rota.numero} - {rota.nome} - usebusao.com",
        },
    )


@router.get("/rotas", response_class=HTMLResponse)
async def todas_rotas(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(500, ge=1, le=1000),
    viacao: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Lista todas as rotas; filtro e busca são client-side (tudo renderizado)."""
    offset = (page - 1) * limit

    # Base query for active routes
    base_query = select(Rota).join(Empresa, Rota.empresa_id == Empresa.id).where(Rota.ativa == True)

    # Count total
    count_query = select(func.count()).select_from(base_query.subquery())
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = (total_items + limit - 1) // limit

    # Get items
    query = (
        base_query.options(selectinload(Rota.empresa))
        .order_by(Rota.numero)
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    rotas = result.scalars().all()

    # ItemList (JSON-LD) das rotas listadas — ajuda o Google a entender a página.
    _base = get_settings().site_base_url.rstrip("/")
    structured_data = [
        {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i + 1,
                    "name": f"Linha {r.numero} - {r.nome}",
                    "url": f"{_base}/rota/{r.slug}",
                }
                for i, r in enumerate(rotas)
            ],
        }
    ]

    return templates.TemplateResponse(
        request,
        "todas_rotas.html",
        {
            "request": request,
            "rotas": rotas,
            "page": page,
            "total_pages": total_pages,
            "limit": limit,
            "viacao_inicial": viacao,
            "structured_data": structured_data,
            "page_title": "Todas as Rotas - usebusao.com",
        },
    )


@router.get("/sobre", response_class=HTMLResponse)
async def sobre_page(request: Request):
    """Renderiza a página institucional sobre o projeto."""
    return templates.TemplateResponse(
        request,
        "sobre.html",
        {
            "request": request,
            "page_title": "Sobre o Projeto - usebusao.com",
        },
    )


@router.get("/metodologia", response_class=HTMLResponse)
async def metodologia_page():
    """Mantém compatibilidade de URL antiga com redirect permanente."""
    return RedirectResponse(url="/sobre", status_code=301)


@router.get("/fontes", response_class=HTMLResponse)
async def fontes_page():
    """Mantém compatibilidade de URL antiga com redirect permanente."""
    return RedirectResponse(url="/sobre", status_code=301)


@router.get("/privacidade", response_class=HTMLResponse)
async def privacidade_page(request: Request):
    """Renderiza a política de privacidade."""
    return templates.TemplateResponse(
        request,
        "privacidade.html",
        {
            "request": request,
            "page_title": "Política de Privacidade - usebusao.com",
        },
    )


@router.get("/termos", response_class=HTMLResponse)
async def termos_page():
    """Mantém compatibilidade de URL antiga com redirect permanente."""
    return RedirectResponse(url="/privacidade#termos", status_code=301)


@router.get("/busca")
async def busca_redirect(q: str = ""):
    """Redirect old search page to home. Search is now inline in the hero."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/", status_code=301)


# --- Sistema de Recados / Contato ---
# Proteção anti-spam em 5 camadas:
#   1. Honeypot: campo invisível que bots preenchem (finge sucesso silenciosamente)
#   2. Token HMAC: timestamp assinado valida que o form veio do nosso servidor
#   3. Desafio JS: hash calculado no browser prova que JavaScript executou
#   4. Rate limit: 1 mensagem por IP a cada 10 minutos (em memória)
#   5. Checkbox "Sou Humano": barreira simples contra bots básicos
# Nas camadas 1-3, bots recebem "sucesso" falso para não saberem que falharam.
import hashlib
import hmac
import uuid
from pathlib import Path as FsPath

from fastapi import File, Form, UploadFile

from ..models import AnimalAdocao, Recado

# Diretório de uploads de imagens do contato
_UPLOADS_DIR = FsPath(__file__).parent.parent / "static" / "uploads" / "recados"
_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

# Limites e configurações de uploads
_IMAGEM_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
_IMAGEM_MAX_ARQUIVOS = 200  # Rotação quando pasta excede esse número
_IMAGEM_DIAS_EXPIRACAO = 90  # Apagar imagens mais antigas que X dias
# Compressão da imagem de contato — economiza disco/egress e mantém o preview
# inline do Telegram (abaixo do limite de 10000px de largura+altura)
_IMAGEM_MAX_DIMENSION = 1600  # Max largura/altura em pixels
_IMAGEM_JPEG_QUALITY = 82

# Magic bytes dos formatos aceitos: JPEG, PNG, WEBP
_MAGIC_BYTES: dict[bytes, str] = {
    b"\xff\xd8\xff": "jpg",
    b"\x89PNG\r\n\x1a\n": "png",
    b"RIFF": "webp",  # WEBP começa com RIFF....WEBP — verificado depois
}

# Rate limiting específico para contato (persistido em state_store).
# Folgado de propósito: só existe para conter flood — não para barrar quem tem
# várias coisas a dizer. Um usuário legítimo cabe tranquilo em 5 msgs/10min.
CONTACT_MAX_ATTEMPTS = 5
CONTACT_WINDOW_SECONDS = 600  # 10 minutos

# Anti-spam: limites de tempo para o desafio de timestamp
_ANTISPAM_MIN_SECONDS = 3  # Mínimo de 3s para preencher (humano)
_ANTISPAM_MAX_SECONDS = 1800  # Máximo de 30min (token não reutilizável indefinidamente)


def _get_antispam_key() -> str:
    """Deriva uma chave para HMAC anti-spam a partir da admin_api_key."""
    return f"antispam:{get_settings().admin_api_key}"


def _generate_form_token() -> str:
    """Gera token assinado com timestamp para o formulário de contato."""
    ts = str(int(time.time()))
    signature = hmac.new(_get_antispam_key().encode(), ts.encode(), hashlib.sha256).hexdigest()
    return f"{ts}.{signature}"


def _classificar_form_token(token: str | None) -> str:
    """Classifica o token do formulário.

    Retorna:
    - ``"ok"``: assinatura válida e dentro da janela de tempo.
    - ``"expirado"``: assinatura válida, mas fora da janela (rápido demais ou
      página aberta tempo demais) — pode ser um usuário legítimo.
    - ``"invalido"``: ausente, malformado ou assinatura forjada — sinal de bot.
    """
    if not token or "." not in token:
        return "invalido"

    parts = token.split(".", 1)
    if len(parts) != 2:
        return "invalido"

    ts_str, signature = parts
    try:
        ts = int(ts_str)
    except ValueError:
        return "invalido"

    expected = hmac.new(_get_antispam_key().encode(), ts_str.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return "invalido"

    elapsed = time.time() - ts
    if elapsed < _ANTISPAM_MIN_SECONDS or elapsed > _ANTISPAM_MAX_SECONDS:
        return "expirado"

    return "ok"


def _verify_form_token(token: str | None) -> bool:
    """Valida token do formulário: HMAC correto e dentro da janela de tempo."""
    return _classificar_form_token(token) == "ok"


async def _verify_turnstile(token: str | None, remote_ip: str | None) -> bool:
    """Valida o token do Cloudflare Turnstile via API (server-side).

    Diferente de um desafio computado no cliente (forjável, pois qualquer valor
    que o navegador calcula um bot também calcula), o Turnstile devolve um token
    que só a Cloudflare sabe validar — o bot não consegue gerar um válido.

    Se ``turnstile_secret_key`` não estiver configurada (dev/testes), a verificação
    é pulada (retorna ``True``) e um aviso é logado. Em produção, configure o secret.
    """
    import logging

    secret = get_settings().turnstile_secret_key
    if not secret:
        logging.getLogger(__name__).warning(
            "TURNSTILE_SECRET_KEY não configurada — verificação anti-bot pulada."
        )
        return True
    if not token:
        return False
    try:
        import httpx

        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={"secret": secret, "response": token, "remoteip": remote_ip or ""},
            )
        return bool(resp.json().get("success"))
    except Exception as exc:
        # Falha de rede/parse ao falar com a Cloudflare: cai em "não verificado"
        # (bloqueia o envio). Registra porque, se persistir, TODO formulário
        # protegido para de funcionar em silêncio.
        await registrar_erro(
            "turnstile",
            "Falha ao contatar a API de verificação do Turnstile",
            detalhes=f"{type(exc).__name__}: {exc}",
        )
        return False


def _check_contact_rate_limit(ip: str) -> bool:
    """Verifica se o IP pode enviar mensagem (1 a cada 10 min)."""
    return state_store.rate_count("contact", ip, CONTACT_WINDOW_SECONDS) < CONTACT_MAX_ATTEMPTS


def _record_contact_attempt(ip: str):
    """Registra envio de mensagem."""
    state_store.rate_record("contact", ip)


def _validar_imagem(dados: bytes) -> str | None:
    """
    Valida uma imagem por magic bytes (não confia apenas na extensão).
    Retorna a extensão ('jpg', 'png', 'webp') se válida, None caso contrário.
    """
    if not dados:
        return None

    # JPEG: começa com FF D8 FF
    if dados[:3] == b"\xff\xd8\xff":
        return "jpg"

    # PNG: assinatura de 8 bytes
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"

    # WEBP: RIFF....WEBP (bytes 0-3 = RIFF, bytes 8-12 = WEBP)
    if dados[:4] == b"RIFF" and len(dados) >= 12 and dados[8:12] == b"WEBP":
        return "webp"

    return None


def _cleanup_old_images() -> None:
    """
    Rotação automática de imagens:
    - Remove imagens com mais de _IMAGEM_DIAS_EXPIRACAO dias
    - Se ainda houver mais de _IMAGEM_MAX_ARQUIVOS, remove as mais antigas
    """
    import datetime as _dt

    try:
        arquivos = sorted(
            _UPLOADS_DIR.glob("*.jpg") | _UPLOADS_DIR.glob("*.png") | _UPLOADS_DIR.glob("*.webp"),
            key=lambda f: f.stat().st_mtime,
        )
    except Exception:
        return

    limite = _dt.utcnow().timestamp() - (_IMAGEM_DIAS_EXPIRACAO * 86400)

    # Remove imagens expiradas
    sobreviventes = []
    for f in arquivos:
        try:
            if f.stat().st_mtime < limite:
                f.unlink(missing_ok=True)
            else:
                sobreviventes.append(f)
        except Exception:
            sobreviventes.append(f)

    # Se ainda há muitos arquivos, remove os mais antigos
    excesso = len(sobreviventes) - _IMAGEM_MAX_ARQUIVOS
    for f in sobreviventes[:excesso]:
        try:
            f.unlink(missing_ok=True)
        except Exception:
            pass


@router.get("/contato", response_class=HTMLResponse)
async def contato_page(request: Request):
    """Renderiza formulário de contato com desafio anti-spam."""
    return templates.TemplateResponse(
        request,
        "contato.html",
        {
            "request": request,
            "page_title": "Fale Conosco - usebusao.com",
            "form_token": _generate_form_token(),
        },
    )


@router.post("/contato", response_class=HTMLResponse)
async def contato_post(
    request: Request,
    nome: str = Form(...),
    email: str | None = Form(None),
    mensagem: str = Form(...),
    # Upload opcional de imagem
    imagem: UploadFile | None = File(None),
    # Campos de segurança
    honeypot_field: str | None = Form(None),
    is_human: str | None = Form(None),
    form_ts: str | None = Form(None, alias="fts"),
    cf_turnstile_response: str | None = Form(None, alias="cf-turnstile-response"),
    db: AsyncSession = Depends(get_db),
):
    """Processa envio do formulário de contato com proteção anti-spam multicamada."""
    new_token = _generate_form_token()
    form_data = {"nome": nome, "email": email, "mensagem": mensagem, "is_human": "true"}
    client_ip = request.client.host if request.client else "unknown"

    def _fake_sucesso():
        """Sinal inequívoco de bot: finge sucesso para não revelar a detecção."""
        return templates.TemplateResponse(
            request,
            "contato.html",
            {
                "request": request,
                "page_title": "Fale Conosco - usebusao.com",
                "sucesso": True,
                "mensagem_feedback": "Mensagem enviada com sucesso!",
            },
        )

    def _erro(msg: str):
        """Erro real e retornável — para casos que um usuário legítimo pode causar."""
        return templates.TemplateResponse(
            request,
            "contato.html",
            {
                "request": request,
                "page_title": "Fale Conosco - usebusao.com",
                "erro": msg,
                "form_data": form_data,
                "form_token": new_token,
            },
        )

    # Filosofia do anti-spam: NÃO perder mensagem de usuário. Só descartamos
    # sinais inequívocos de bot (honeypot, token ausente/forjado — que um
    # navegador real nunca produz). Todo o resto é SALVO; no máximo marcamos como
    # suspeito para você triar no painel. Melhor um pouco de spam do que perder
    # um recado legítimo.

    # Descartes rígidos (não é o nosso formulário / bot puro): finge sucesso.
    if honeypot_field:
        return _fake_sucesso()
    token_status = _classificar_form_token(form_ts)
    if token_status == "invalido":
        return _fake_sucesso()

    # Rate limit: única barreira que ainda bloqueia — protege o banco de flood.
    # Mensagem honesta (não some em silêncio) e limite folgado (ver CONTACT_MAX_ATTEMPTS).
    if not _check_contact_rate_limit(client_ip):
        return _erro("Você já enviou algumas mensagens agora há pouco. Aguarde alguns minutos.")

    # Sinais brandos: não bloqueiam, só marcam como suspeito.
    motivos_suspeita: list[str] = []
    if token_status == "expirado":
        motivos_suspeita.append("formulário aberto por muito tempo")
    if not await _verify_turnstile(cf_turnstile_response, client_ip):
        motivos_suspeita.append("verificação anti-robô não validou")
    if is_human != "true":
        motivos_suspeita.append("sem confirmação humana")

    # 6. Processar imagem (se enviada)
    imagem_path_salvo: str | None = None
    if imagem and imagem.filename:
        # Ler os primeiros bytes para validar o formato
        dados_imagem = await imagem.read()

        # Verificar tamanho
        if len(dados_imagem) > _IMAGEM_MAX_BYTES:
            return templates.TemplateResponse(
                request,
                "contato.html",
                {
                    "request": request,
                    "page_title": "Fale Conosco - usebusao.com",
                    "erro": "A imagem deve ter no máximo 5MB.",
                    "form_data": {"nome": nome, "email": email, "mensagem": mensagem},
                    "form_token": new_token,
                },
            )

        # Validar por magic bytes — não confiar na extensão
        ext = _validar_imagem(dados_imagem)
        if ext is None:
            return templates.TemplateResponse(
                request,
                "contato.html",
                {
                    "request": request,
                    "page_title": "Fale Conosco - usebusao.com",
                    "erro": "Formato de imagem inválido. Aceito apenas JPEG, PNG ou WEBP.",
                    "form_data": {"nome": nome, "email": email, "mensagem": mensagem},
                    "form_token": new_token,
                },
            )

        # Comprimir: resize + strip EXIF + JPEG. Reduz egress e mantém o
        # preview inline do Telegram. Se falhar, salva o original validado.
        dados_comprimidos = _comprimir_imagem(
            dados_imagem, _IMAGEM_MAX_DIMENSION, _IMAGEM_JPEG_QUALITY, "JPEG"
        )
        if dados_comprimidos is not None:
            dados_imagem = dados_comprimidos
            ext = "jpg"

        # Salvar com nome seguro (UUID — sem nome original do usuário)
        nome_arquivo = f"{uuid.uuid4().hex}.{ext}"
        caminho_arquivo = _UPLOADS_DIR / nome_arquivo
        caminho_arquivo.write_bytes(dados_imagem)
        imagem_path_salvo = f"uploads/recados/{nome_arquivo}"

        # Rotação automática em background (não bloqueia a resposta)
        _cleanup_old_images()

    # 7. Salvar recado (sempre — mensagem de usuário nunca é descartada aqui)
    suspeito = bool(motivos_suspeita)
    novo_recado = Recado(
        nome=nome,
        email=email,
        mensagem=mensagem,
        imagem_path=imagem_path_salvo,
        ip_origem=client_ip,
        user_agent=request.headers.get("user-agent"),
        lido=False,
        suspeito=suspeito,
        motivo_suspeita=("; ".join(motivos_suspeita) or None),
    )
    db.add(novo_recado)
    await db.commit()

    _record_contact_attempt(client_ip)

    # Notifica na cc só mensagens limpas — evita encher seu telefone de spam.
    # As marcadas como suspeitas ficam para triagem no painel de recados.
    if not suspeito:
        remetente = f"{nome} ({email})" if email else nome
        carta = (
            "Oi, chegou uma mensagem de contato no usebusao.\n\n"
            f"De: {remetente}\n\n"
            f"Mensagem:\n{mensagem}"
        )
        imagem_url = None
        if imagem_path_salvo:
            imagem_url = f"{get_settings().site_base_url}/static/{imagem_path_salvo}"
        await notificar_cc(carta, imagem_url=imagem_url)

    return templates.TemplateResponse(
        request,
        "contato.html",
        {
            "request": request,
            "page_title": "Fale Conosco - usebusao.com",
            "sucesso": True,
            "mensagem_feedback": "Mensagem enviada! Obrigado pelo contato.",
        },
    )


# ── Adote uma Patinha ───────────────────────────────────────────────────────

_ADOCAO_UPLOADS_DIR = FsPath(__file__).parent.parent / "static" / "uploads" / "adocao"
_ADOCAO_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

_ADOCAO_MAX_FOTOS = 3
_ADOCAO_IMAGEM_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
_ADOCAO_MAX_DIMENSION = 1200  # Max width/height in pixels
_ADOCAO_WEBP_QUALITY = 80

# Rate limiting para envio de adoção (persistido em state_store)
ADOCAO_MAX_ATTEMPTS = 1
ADOCAO_WINDOW_SECONDS = 600  # 10 minutos


def _check_adocao_rate_limit(ip: str) -> bool:
    return state_store.rate_count("adocao", ip, ADOCAO_WINDOW_SECONDS) < ADOCAO_MAX_ATTEMPTS


def _record_adocao_attempt(ip: str):
    state_store.rate_record("adocao", ip)


@router.get("/adote", response_class=HTMLResponse)
async def pagina_adote(
    request: Request,
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
):
    """Feed público de animais para adoção."""
    limit = 12
    offset = (page - 1) * limit

    count_query = select(func.count(AnimalAdocao.id)).where(
        AnimalAdocao.aprovado == True,
        AnimalAdocao.ativo == True,
    )
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = max(1, (total_items + limit - 1) // limit)

    query = (
        select(AnimalAdocao)
        .where(AnimalAdocao.aprovado == True, AnimalAdocao.ativo == True)
        .order_by(AnimalAdocao.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    animais = result.scalars().all()

    return templates.TemplateResponse(
        request,
        "adote.html",
        {
            "request": request,
            "page_title": "Adote uma Patinha - usebusao.com",
            "meta_description": "Animais para adoção na região de São João del Rei. Encontre seu novo melhor amigo!",
            "animais": animais,
            "page": page,
            "total_pages": total_pages,
            "total_items": total_items,
        },
    )


@router.get("/adote/enviar", response_class=HTMLResponse)
async def pagina_adote_enviar(request: Request):
    """Formulário para enviar animal para adoção."""
    return templates.TemplateResponse(
        request,
        "adote_enviar.html",
        {
            "request": request,
            "page_title": "Enviar Animal para Adoção - usebusao.com",
            "form_token": _generate_form_token(),
            "form_data": None,
            "sucesso": False,
            "erro": None,
        },
    )


def _sanitize_text(text: str) -> str:
    """Strip HTML tags and escape special chars."""
    import html as _html

    # Remove HTML tags
    cleaned = re.sub(r"<[^>]+>", "", text)
    # Escape remaining HTML entities
    cleaned = _html.escape(cleaned, quote=True)
    return cleaned.strip()


def _sanitize_phone(phone: str) -> str:
    """Extract only digits from phone number."""
    return re.sub(r"\D", "", phone)


def _comprimir_imagem(
    dados: bytes, max_dim: int, quality: int, formato: str = "WEBP"
) -> bytes | None:
    """
    Valida, sanitiza e comprime uma imagem com Pillow.
    - Valida que é uma imagem real (não um arquivo disfarçado)
    - Remove EXIF/metadados
    - Faz resize se maior que max_dim
    - Recomprime no formato indicado (WEBP ou JPEG)
    Retorna os bytes comprimidos ou None se inválida.
    """
    import io

    try:
        from PIL import Image

        img = Image.open(io.BytesIO(dados))
        img.verify()  # confirma que é uma imagem válida

        # reabre após verify (que invalida o objeto)
        img = Image.open(io.BytesIO(dados))

        # converte RGBA/P para RGB (WebP/JPEG não lidam bem com transparência)
        if img.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")

        # resize se maior que o limite
        w, h = img.size
        if w > max_dim or h > max_dim:
            ratio = min(max_dim / w, max_dim / h)
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

        # salva no formato indicado (strip de todos os metadados)
        output = io.BytesIO()
        if formato == "JPEG":
            img.save(output, format="JPEG", quality=quality, optimize=True)
        else:
            img.save(output, format="WEBP", quality=quality, method=4)
        return output.getvalue()
    except Exception:
        return None


def _processar_imagem_adocao(dados: bytes) -> bytes | None:
    """Comprime imagem de adoção em WebP (wrapper de _comprimir_imagem)."""
    return _comprimir_imagem(dados, _ADOCAO_MAX_DIMENSION, _ADOCAO_WEBP_QUALITY, "WEBP")


def _validar_imagem_adocao(dados: bytes) -> bool:
    """Check if data looks like a valid image (JPEG/PNG/WebP/AVIF)."""
    if not dados or len(dados) < 12:
        return False
    # JPEG
    if dados[:3] == b"\xff\xd8\xff":
        return True
    # PNG
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    # WebP
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return True
    # AVIF (ftyp box with avif/avis brand)
    if len(dados) >= 12 and dados[4:8] == b"ftyp":
        brand = dados[8:12]
        if brand in (b"avif", b"avis", b"mif1"):
            return True
    return False


@router.post("/adote/enviar", response_class=HTMLResponse)
async def processar_adote_enviar(
    request: Request,
    db: AsyncSession = Depends(get_db),
    nome_animal: str = Form(...),
    descricao: str = Form(""),
    cidade: str = Form(...),
    whatsapp: str = Form(...),
    nome_responsavel: str = Form(""),
    honeypot_field: str = Form(""),
    fts: str = Form(""),
    cf_turnstile_response: str | None = Form(None, alias="cf-turnstile-response"),
    is_human: str = Form(""),
    foto1: UploadFile | None = File(None),
    foto2: UploadFile | None = File(None),
    foto3: UploadFile | None = File(None),
):
    """Processa envio de animal para adoção."""
    form_data = {
        "nome_animal": nome_animal,
        "descricao": descricao,
        "cidade": cidade,
        "whatsapp": whatsapp,
        "nome_responsavel": nome_responsavel,
    }

    def _erro(msg: str):
        return templates.TemplateResponse(
            request,
            "adote_enviar.html",
            {
                "request": request,
                "page_title": "Enviar Animal para Adoção - usebusao.com",
                "form_token": _generate_form_token(),
                "form_data": form_data,
                "sucesso": False,
                "erro": msg,
            },
        )

    # Anti-spam checks
    if honeypot_field:
        return _erro("Erro no envio. Tente novamente.")

    if not _verify_form_token(fts):
        return _erro("Formulário expirado. Recarregue a página e tente novamente.")

    client_ip_turnstile = request.client.host if request.client else None
    if not await _verify_turnstile(cf_turnstile_response, client_ip_turnstile):
        return _erro("Verificação anti-robô falhou. Recarregue a página e tente novamente.")

    if is_human != "true":
        return _erro("Confirme que você é humano.")

    # Rate limiting.
    # Usa request.client.host (já reescrito pelo ProxyHeadersMiddleware a partir
    # do proxy confiável). Ler o header X-Forwarded-For cru seria spoofável e
    # permitiria furar o rate-limit enviando IPs falsos.
    client_ip = request.client.host if request.client else "unknown"
    if not _check_adocao_rate_limit(client_ip):
        return _erro("Você já enviou um animal recentemente. Aguarde alguns minutos.")

    # Sanitize and validate fields
    nome_animal = _sanitize_text(nome_animal)[:100]
    descricao = _sanitize_text(descricao)[:1000]
    cidade = _sanitize_text(cidade)[:100]
    nome_responsavel = _sanitize_text(nome_responsavel)[:100]
    whatsapp = _sanitize_phone(whatsapp)[:11]

    if not nome_animal or len(nome_animal) < 2:
        return _erro("Nome do animal deve ter pelo menos 2 caracteres.")

    if not cidade or len(cidade) < 2:
        return _erro("Informe a cidade.")

    if not whatsapp or len(whatsapp) < 10 or len(whatsapp) > 11:
        return _erro("WhatsApp inválido. Informe DDD + número (10 ou 11 dígitos).")

    # Process photos with Pillow compression
    fotos_paths: list[str] = []
    fotos_upload = [f for f in [foto1, foto2, foto3] if f and f.filename]

    if not fotos_upload:
        return _erro("Envie pelo menos uma foto do animal.")

    for foto in fotos_upload:
        dados = await foto.read()

        if len(dados) > _ADOCAO_IMAGEM_MAX_BYTES:
            return _erro("Cada foto deve ter no máximo 5MB.")

        if not _validar_imagem_adocao(dados):
            return _erro("Formato de imagem inválido. Aceito: JPEG, PNG, WebP ou AVIF.")

        # Process with Pillow: validate, resize, strip metadata, convert to WebP
        webp_dados = _processar_imagem_adocao(dados)
        if not webp_dados:
            return _erro("Não foi possível processar a imagem. Tente outro arquivo.")

        nome_arquivo = f"{uuid.uuid4().hex}.webp"
        caminho = _ADOCAO_UPLOADS_DIR / nome_arquivo
        caminho.write_bytes(webp_dados)
        fotos_paths.append(f"uploads/adocao/{nome_arquivo}")

    # Save to database
    novo_animal = AnimalAdocao(
        nome_animal=nome_animal,
        descricao=descricao,
        cidade=cidade,
        whatsapp=whatsapp,
        nome_responsavel=nome_responsavel,
        aprovado=False,
        ativo=True,
        ip_origem=client_ip,
    )
    novo_animal.fotos = fotos_paths

    # Gerar código de gestão
    from ..utils.palavras_gestao import gerar_codigo_gestao

    codigo = await gerar_codigo_gestao(db)
    novo_animal.codigo_gestao = codigo

    db.add(novo_animal)
    await db.commit()

    _record_adocao_attempt(client_ip)

    return templates.TemplateResponse(
        request,
        "adote_enviar.html",
        {
            "request": request,
            "page_title": "Enviar Animal para Adoção - usebusao.com",
            "form_token": "",
            "form_data": None,
            "sucesso": True,
            "codigo_gestao": codigo,
            "erro": None,
        },
    )


# ---------------------------------------------------------------------------
# Remoção self-service de post de adoção via código de gestão
# ---------------------------------------------------------------------------

_MOTIVOS_REMOCAO = [
    "Animal foi adotado",
    "Desisti de doar",
    "Informações incorretas",
    "Outro motivo",
]


@router.post("/adote/remover")
async def remover_adote_selfservice(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Remove post de adoção via código de gestão (self-service)."""
    body = await request.json()
    codigo = (body.get("codigo") or "").strip().lower()
    motivo = (body.get("motivo") or "").strip()

    if not codigo or motivo not in _MOTIVOS_REMOCAO:
        return JSONResponse(
            {"success": False, "detail": "Dados inválidos."},
            status_code=400,
        )

    result = await db.execute(
        select(AnimalAdocao).where(
            func.lower(AnimalAdocao.codigo_gestao) == codigo,
            AnimalAdocao.ativo == True,  # noqa: E712
            AnimalAdocao.aprovado == True,  # noqa: E712
        )
    )
    animal = result.scalar_one_or_none()

    if not animal:
        return JSONResponse(
            {"success": False, "detail": "Código não encontrado ou publicação já removida."},
            status_code=404,
        )

    animal.ativo = False
    animal.motivo_remocao = motivo
    animal.removido_em = utcnow()
    animal.removido_por = "usuario"
    await db.commit()

    return JSONResponse({"success": True})


@router.post("/api/voto-design")
async def votar_design(request: Request, db: AsyncSession = Depends(get_db)):
    """Registra o voto do visitante sobre o novo design (gostou / não gostou).

    Um voto por IP (revotar apenas atualiza a escolha) — evita spam por refresh.
    Retorna os totais agregados.
    """
    body = await request.json()
    gostou = bool(body.get("gostou"))
    client_ip = request.client.host if request.client else None

    existente = None
    if client_ip:
        existente = (
            await db.execute(
                select(VotoDesign).where(VotoDesign.ip_origem == client_ip)
            )
        ).scalar_one_or_none()

    if existente is not None:
        existente.gostou = gostou
    else:
        db.add(VotoDesign(gostou=gostou, ip_origem=client_ip))
    await db.commit()

    positivos = (
        await db.execute(
            select(func.count(VotoDesign.id)).where(VotoDesign.gostou == True)  # noqa: E712
        )
    ).scalar() or 0
    negativos = (
        await db.execute(
            select(func.count(VotoDesign.id)).where(VotoDesign.gostou == False)  # noqa: E712
        )
    ).scalar() or 0

    return JSONResponse({"success": True, "gostou": positivos, "nao_gostou": negativos})
