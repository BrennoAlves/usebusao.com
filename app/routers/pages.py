"""
Rotas de páginas públicas do UseBusao.

Renderiza as páginas do frontend: home (com busca, favoritos e rotas populares),
detalhes de empresa, detalhes de rota com tabela de horários, e listagem geral.
"""

import itertools
import re
import time
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.timeutils import agora_sp, formatar_local, utcnow

from ..config import get_settings
from ..database import get_db
from ..models import (
    Empresa,
    EventoEspecial,
    Horario,
    HorarioEspecial,
    MudancaHorario,
    Rota,
    VotoDesign,
)
from ..services.conteudo_rota import gerar_conteudo_rota
from ..services.corredores import agrupar_corredores, montar_corredor, slug_do_corredor
from ..services.envio_publico import (
    PoliticaEnvio,
    avaliar_envio,
    chave_antispam,
    checar_imagem,
    comprimir_imagem,
    gerar_token,
    registrar_tentativa,
    sanitizar_texto,
    somente_digitos,
)
from ..services.estatisticas import get_rotas_populares, registrar_acesso
from ..services.feriados import dia_efetivo, nome_feriado
from ..services.mudancas import resumir
from ..services.quadro_horarios import (
    PERIODOS,
    montar_quadro,
    montar_quadro_evento,
    periodo_do_dia,
)
from ..utils.cores import cor_linha
from ..utils.estatico import estatico_existe, filtrar_estaticos
from ..utils.notificacoes import notificar_cc

# Nome antigo mantido porque os testes de integração do formulário de contato o
# importam daqui para assinar tokens.
_get_antispam_key = chave_antispam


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
        for periodo in PERIODOS:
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


router = APIRouter()

# Setup templates (templates/ is inside app/)
app_path = Path(__file__).parent.parent
templates = Jinja2Templates(directory=app_path / "templates")

# Cache busting: timestamp gerado ao iniciar o app (muda a cada deploy/restart)
templates.env.globals["cache_v"] = str(int(time.time()))

# Site key pública do Turnstile, disponível em todos os templates (anti-bot).
templates.env.globals["turnstile_site_key"] = get_settings().turnstile_site_key


templates.env.globals["cor_linha"] = cor_linha
templates.env.globals["estatico_existe"] = estatico_existe
templates.env.globals["filtrar_estaticos"] = filtrar_estaticos

# Datas do banco são UTC naive; exibir sem passar por aqui adianta tudo em 3h.
templates.env.filters["hora_local"] = formatar_local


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
async def rota_page(
    request: Request,
    rota_slug: str,
    db: AsyncSession = Depends(get_db),
    source: str | None = Query(None),
    origem: str | None = Query(None),
    ref: str | None = Query(None),
    utm_source: str | None = Query(None),
):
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

    # Register access for statistics. A origem vem do ?ref= que o botão de
    # compartilhar coloca no link — sem ler isso aqui, todo acesso vindo de um
    # link colado no WhatsApp continuaria caindo em "direto/orgânico".
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    tracking_source = source or origem or ref or utm_source
    await registrar_acesso(db, rota.id, client_ip, user_agent, origem=tracking_source)

    # Group schedules by direction and period (new structure)
    horarios_tabela = montar_quadro(rota, rota.horarios)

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

    # Mudanças recentes: o scraping detecta todo dia e até aqui isso morria no
    # admin — quem pega o ônibus descobria perdendo ele.
    mudancas_recentes = resumir(
        (
            await db.execute(
                select(MudancaHorario)
                .where(
                    MudancaHorario.rota_id == rota.id,
                    MudancaHorario.data >= utcnow() - timedelta(days=60),
                )
                .order_by(MudancaHorario.data.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )

    observacoes_lista = _parse_observacoes(rota.observacoes)
    legendas = _build_legendas(observacoes_lista, horarios_tabela)

    # Conteúdo textual único (SEO): texto "Sobre a linha" + FAQ derivados dos dados.
    conteudo_rota = gerar_conteudo_rota(rota, horarios_tabela)
    structured_data = _build_rota_jsonld(rota, rota.empresa, conteudo_rota)

    # Verificar evento especial ativo para esta rota
    from datetime import date as date_cls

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
        horarios_especiais_tabela = montar_quadro_evento(rota, especiais)
        max_linhas_especial = max(
            len(horarios_especiais_tabela["dir1"]["todos"]),
            len(horarios_especiais_tabela["dir2"]["todos"]),
            1,
        )

    # Tipo do dia atual (fuso de São Paulo) para o seletor de dia abrir no dia certo.
    # Em feriado vale a grade de domingo, e a página diz o porquê — sem o aviso,
    # o usuário vê a aba "Dom/Fer" aberta numa terça e acha que é bug.
    hoje_sp = agora_sp().date()
    dia_tipo_hoje = periodo_do_dia(dia_efetivo(hoje_sp))
    feriado_hoje = nome_feriado(hoje_sp)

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
            "dia_semana_hoje": hoje_sp.weekday(),
            "feriado_hoje": feriado_hoje,
            "corredor_slug": slug_do_corredor(rota.origem, rota.destino),
            "mudancas_recentes": mudancas_recentes,
            "conteudo_rota": conteudo_rota,
            "structured_data": structured_data,
            "page_title": f"Rota {rota.numero} - {rota.nome} - usebusao.com",
        },
    )


async def _carregar_corredores(db: AsyncSession) -> dict:
    """Todos os corredores a partir das rotas ativas (com empresa carregada)."""
    rotas = (
        (
            await db.execute(
                select(Rota).options(selectinload(Rota.empresa)).where(Rota.ativa == True)
            )
        )
        .scalars()
        .all()
    )
    return agrupar_corredores(rotas)


@router.get("/corredores", response_class=HTMLResponse)
async def corredores_index(request: Request, db: AsyncSession = Depends(get_db)):
    """Índice dos trechos: 'de onde para onde', em vez de 'qual linha'."""
    corredores = await _carregar_corredores(db)
    lista = sorted(corredores.values(), key=lambda c: (-len(c.rotas), c.ponta_a))
    return templates.TemplateResponse(
        request,
        "corredores.html",
        {
            "request": request,
            "corredores": lista,
            "page_title": "Trechos de ônibus — São João del-Rei e região",
        },
    )


@router.get("/corredor/{slug}", response_class=HTMLResponse)
async def corredor_page(
    request: Request,
    slug: str,
    db: AsyncSession = Depends(get_db),
    source: str | None = Query(None),
    origem: str | None = Query(None),
    ref: str | None = Query(None),
    utm_source: str | None = Query(None),
):
    """Um trecho, todas as linhas e viações que o servem, nos dois sentidos."""
    corredores = await _carregar_corredores(db)
    corredor = corredores.get(slug)
    if not corredor:
        raise HTTPException(status_code=404, detail="Trecho não encontrado")

    client_ip = request.client.host if request.client else None
    tracking_source = source or origem or ref or utm_source
    await registrar_acesso(
        db,
        rota_id=None,
        ip=client_ip,
        user_agent=request.headers.get("user-agent"),
        origem=tracking_source,
    )

    ids = [r.id for r in corredor.rotas]
    horarios = (await db.execute(select(Horario).where(Horario.rota_id.in_(ids)))).scalars().all()
    por_rota: dict[int, list] = {}
    for h in horarios:
        por_rota.setdefault(h.rota_id, []).append(h)

    agora = agora_sp().replace(tzinfo=None)
    quadro = montar_corredor(corredor, por_rota, agora)
    feriado = nome_feriado(agora.date())

    return templates.TemplateResponse(
        request,
        "corredor.html",
        {
            "request": request,
            "corredor": corredor,
            "quadro": quadro,
            "feriado_hoje": feriado,
            "page_title": f"Ônibus {corredor.ponta_a} para {corredor.ponta_b} — horários",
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
import uuid
from pathlib import Path as FsPath

from fastapi import File, Form, UploadFile

from ..models import AnimalAdocao, Recado

# Diretório de uploads de imagens do contato
_UPLOADS_DIR = FsPath(__file__).parent.parent / "static" / "uploads" / "recados"
_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

# Rotação da pasta de uploads do contato (ver _rotacionar_uploads).
#
# O gatilho é o tamanho da pasta, não a idade nem a contagem: a maioria dos
# recados não tem imagem, então a pasta quase não cresce e um teto por dias ou
# por número de arquivos só apagaria anexo de recado legítimo à toa. O que
# importa é o disco da VM (e2-micro free tier) — abaixo do teto, nada é apagado.
_UPLOADS_TETO_BYTES = 500 * 1024 * 1024
# Ao estourar, limpa até bem abaixo do teto em vez de raspar o mínimo: assim a
# rotação roda raramente e libera espaço de verdade, em vez de disparar de novo
# no próximo upload.
_UPLOADS_ALVO_BYTES = _UPLOADS_TETO_BYTES // 2
# Compressão da imagem de contato — economiza disco/egress e mantém o preview
# inline do Telegram (abaixo do limite de 10000px de largura+altura)
_IMAGEM_MAX_DIMENSION = 1600  # Max largura/altura em pixels
_IMAGEM_JPEG_QUALITY = 82

# A política do contato: NÃO perder mensagem de usuário. Aqui nenhum sinal
# descarta nem bloqueia — todos só marcam, e o recado é sempre salvo e sempre
# notificado. Vale para o honeypot e para o token forjado também: girar a
# ADMIN_API_KEY invalida os tokens em aberto, e quem estivesse com o formulário
# carregado perdia a mensagem em silêncio.
#
# As camadas ligadas são as que o histórico mostrou servirem para alguma coisa.
# Nos 11 spams guardados nos backups (jul–ago/2026), o Turnstile pegou 11 de 11
# e nenhuma das 4 mensagens reais foi marcada; a janela do token nunca acusou
# sozinha e a checkbox "sou humano" nunca acusou nada — as duas só sabiam errar
# contra quem escreve devagar. Por isso "token_janela" e "humano" ficam de fora.
#
# O rate-limit é folgado de propósito: existe para conter flood, não para barrar
# quem tem várias coisas a dizer.
POLITICA_CONTATO = PoliticaEnvio(
    escopo="contact",
    limite=5,
    janela=600,  # 10 minutos
    camadas=frozenset({"honeypot", "token", "turnstile"}),
    sinal_forte="suspeito",
    sinal_fraco="suspeito",
    imagem_formatos=("jpg", "png", "webp"),
    imagem_max_bytes=5 * 1024 * 1024,
)

# Lido pelos testes de integração do formulário de contato.
CONTACT_MAX_ATTEMPTS = POLITICA_CONTATO.limite

# Texto que descreve cada indício no campo motivo_suspeita do recado.
_SUSPEITA_CONTATO = {
    "honeypot": "campo escondido preenchido",
    "token_invalido": "formulário sem token válido",
    "turnstile": "verificação anti-robô não validou",
}


def _rotacionar_uploads(pasta: FsPath) -> None:
    """Apaga as imagens mais antigas de ``pasta`` se ela passar de ``_UPLOADS_TETO_BYTES``.

    Abaixo do teto não apaga nada — é o caso normal, já que a maioria dos recados
    vem sem imagem. Quando passa, apaga da mais antiga para a mais nova até
    chegar em ``_UPLOADS_ALVO_BYTES``.

    O mesmo teto serve às duas pastas (recados e adoção): o que está sendo
    protegido é o disco da VM, e não há motivo para uma valer mais que a outra.
    """
    import logging

    logger = logging.getLogger(__name__)

    try:
        # (mtime, tamanho, caminho) de uma vez: um stat por arquivo.
        arquivos = []
        total = 0
        for f in itertools.chain(
            pasta.glob("*.jpg"),
            pasta.glob("*.png"),
            pasta.glob("*.webp"),
        ):
            info = f.stat()
            arquivos.append((info.st_mtime, info.st_size, f))
            total += info.st_size
    except Exception:
        # Nunca propaga: roda dentro do fluxo de upload do contato. Mas loga — o
        # silêncio aqui já escondeu um TypeError que anulou a rotação inteira.
        logger.exception("Falha ao listar imagens para rotação")
        return

    if total <= _UPLOADS_TETO_BYTES:
        return

    logger.warning(
        "%s em %.1f MB (teto %.1f MB) — rotacionando até %.1f MB",
        pasta.name,
        total / 1048576,
        _UPLOADS_TETO_BYTES / 1048576,
        _UPLOADS_ALVO_BYTES / 1048576,
    )

    apagados = 0
    for _mtime, tamanho, f in sorted(arquivos):  # mais antigo primeiro
        if total <= _UPLOADS_ALVO_BYTES:
            break
        try:
            f.unlink(missing_ok=True)
        except Exception:
            logger.exception("Falha ao apagar %s na rotação", f.name)
            continue
        total -= tamanho
        apagados += 1

    logger.warning(
        "Rotação apagou %d imagens de %s; pasta em %.1f MB",
        apagados,
        pasta.name,
        total / 1048576,
    )


@router.get("/contato", response_class=HTMLResponse)
async def contato_page(request: Request):
    """Renderiza formulário de contato com desafio anti-spam."""
    return templates.TemplateResponse(
        request,
        "contato.html",
        {
            "request": request,
            "page_title": "Fale Conosco - usebusao.com",
            "form_token": gerar_token(),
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
    form_ts: str | None = Form(None, alias="fts"),
    cf_turnstile_response: str | None = Form(None, alias="cf-turnstile-response"),
    db: AsyncSession = Depends(get_db),
):
    """Adapter HTTP do contato: monta a política, chama o portão, traduz o veredito."""
    form_data = {"nome": nome, "email": email, "mensagem": mensagem}
    client_ip = request.client.host if request.client else "unknown"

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
                "form_token": gerar_token(),
            },
        )

    veredito = await avaliar_envio(
        POLITICA_CONTATO,
        client_ip,
        honeypot=honeypot_field,
        token=form_ts,
        turnstile=cf_turnstile_response,
    )
    if veredito.veredito == "limitado":
        return _erro("Você já enviou algumas mensagens agora há pouco. Aguarde alguns minutos.")

    # Corta no tamanho que as colunas prometem. Sem isso o SQLite aceita
    # qualquer coisa em silêncio (VARCHAR não é imposto), o painel renderiza a
    # mensagem inteira e a mesma linha estouraria em PostgreSQL. Só corta — não
    # tira tags como a adoção faz, porque aqui o texto é a mensagem em si e
    # "linha 3 <-> linha 4" viraria outra coisa; escapar é do Jinja.
    nome = nome[:100]
    email = email[:255] if email else email
    mensagem = mensagem[:2000]

    # 6. Processar imagem (se enviada)
    # Anexo de envio com sinal forte não vai para o disco: o texto é salvo do
    # mesmo jeito, mas guardar imagem do que só um bot produz enche a pasta, e a
    # rotação apaga da mais antiga para a mais nova — as de gente real primeiro.
    anexo_aceito = not ({"honeypot", "token_invalido"} & set(veredito.motivos))
    imagem_path_salvo: str | None = None
    if imagem and imagem.filename and anexo_aceito:
        dados_imagem = await imagem.read()

        ext, recusa = checar_imagem(dados_imagem, POLITICA_CONTATO)
        if recusa == "grande":
            return _erro("A imagem deve ter no máximo 5MB.")
        if recusa:
            return _erro("Formato de imagem inválido. Aceito apenas JPEG, PNG ou WEBP.")

        # Comprimir: resize + strip EXIF + JPEG. Reduz egress e mantém o
        # preview inline do Telegram. Se falhar, salva o original validado.
        dados_comprimidos = comprimir_imagem(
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

        # No caso normal isso é só um stat por imagem da pasta e retorna sem
        # apagar nada; só faz trabalho de verdade se a pasta passar do teto.
        _rotacionar_uploads(_UPLOADS_DIR)

    # 7. Salvar recado (sempre — mensagem de usuário nunca é descartada aqui)
    motivos_suspeita = [_SUSPEITA_CONTATO.get(m, m) for m in veredito.motivos]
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

    registrar_tentativa(POLITICA_CONTATO, client_ip)

    # Notifica sempre. O suspeito vai como uma linha só, sem o corpo: você fica
    # sabendo que chegou algo sem receber golpe de cripto no telefone, e se for
    # falso positivo a mensagem está a um clique no painel — em vez de existir
    # só no banco, esperando alguém lembrar de abrir a página de recados.
    # ponytail: se o volume de spam crescer a ponto de incomodar, o passo
    # seguinte é agrupar os suspeitos num resumo diário, não voltar a silenciar.
    remetente = f"{nome} ({email})" if email else nome
    imagem_url = None
    if imagem_path_salvo:
        imagem_url = f"{get_settings().site_base_url}/static/{imagem_path_salvo}"

    if suspeito:
        await notificar_cc(
            f"Recado marcado como suspeito de {remetente} "
            f"({'; '.join(motivos_suspeita)}). Está no painel de recados."
        )
    else:
        await notificar_cc(
            "Oi, chegou uma mensagem de contato no usebusao.\n\n"
            f"De: {remetente}\n\n"
            f"Mensagem:\n{mensagem}",
            imagem_url=imagem_url,
        )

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

_ADOCAO_MAX_DIMENSION = 1200  # Max largura/altura em pixels
_ADOCAO_WEBP_QUALITY = 80

# A política da adoção é o oposto da do contato: aqui todo indício, forte ou
# fraco, recusa o envio com erro na tela. O post vai para uma fila de aprovação
# manual e o autor está na frente do formulário para corrigir e reenviar — não
# há mensagem a perder.
POLITICA_ADOCAO = PoliticaEnvio(
    escopo="adocao",
    limite=1,
    janela=600,  # 10 minutos
    camadas=frozenset({"honeypot", "token", "token_janela", "turnstile", "humano"}),
    sinal_forte="bloqueado",
    sinal_fraco="bloqueado",
    imagem_formatos=("jpg", "png", "webp", "avif"),
    imagem_max_bytes=5 * 1024 * 1024,
)

# O que o usuário lê para cada motivo de recusa.
_RECUSA_ADOCAO = {
    "honeypot": "Erro no envio. Tente novamente.",
    "token_invalido": "Formulário expirado. Recarregue a página e tente novamente.",
    "token_expirado": "Formulário expirado. Recarregue a página e tente novamente.",
    "turnstile": "Verificação anti-robô falhou. Recarregue a página e tente novamente.",
    "humano": "Confirme que você é humano.",
    "limite": "Você já enviou um animal recentemente. Aguarde alguns minutos.",
}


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
            "form_token": gerar_token(),
            "form_data": None,
            "sucesso": False,
            "erro": None,
        },
    )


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
    """Adapter HTTP da adoção: monta a política, chama o portão, traduz o veredito."""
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
                "form_token": gerar_token(),
                "form_data": form_data,
                "sucesso": False,
                "erro": msg,
            },
        )

    # Usa request.client.host (já reescrito pelo ProxyHeadersMiddleware a partir
    # do proxy confiável). Ler o header X-Forwarded-For cru seria spoofável e
    # permitiria furar o rate-limit enviando IPs falsos.
    client_ip = request.client.host if request.client else "unknown"
    veredito = await avaliar_envio(
        POLITICA_ADOCAO,
        client_ip,
        honeypot=honeypot_field,
        token=fts,
        turnstile=cf_turnstile_response,
        humano=is_human,
    )
    if veredito.veredito != "aceito":
        return _erro(_RECUSA_ADOCAO[veredito.motivos[0]])

    # Sanitize and validate fields
    nome_animal = sanitizar_texto(nome_animal)[:100]
    descricao = sanitizar_texto(descricao)[:1000]
    cidade = sanitizar_texto(cidade)[:100]
    nome_responsavel = sanitizar_texto(nome_responsavel)[:100]
    whatsapp = somente_digitos(whatsapp)[:11]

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

        _ext, recusa = checar_imagem(dados, POLITICA_ADOCAO)
        if recusa == "grande":
            return _erro("Cada foto deve ter no máximo 5MB.")
        if recusa:
            return _erro("Formato de imagem inválido. Aceito: JPEG, PNG, WebP ou AVIF.")

        # Process with Pillow: validate, resize, strip metadata, convert to WebP
        webp_dados = comprimir_imagem(dados, _ADOCAO_MAX_DIMENSION, _ADOCAO_WEBP_QUALITY, "WEBP")
        if not webp_dados:
            return _erro("Não foi possível processar a imagem. Tente outro arquivo.")

        nome_arquivo = f"{uuid.uuid4().hex}.webp"
        caminho = _ADOCAO_UPLOADS_DIR / nome_arquivo
        caminho.write_bytes(webp_dados)
        fotos_paths.append(f"uploads/adocao/{nome_arquivo}")

    if fotos_paths:
        # Mesmo teto de disco dos recados — até 3 fotos por animal cresce rápido.
        _rotacionar_uploads(_ADOCAO_UPLOADS_DIR)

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

    registrar_tentativa(POLITICA_ADOCAO, client_ip)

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
            await db.execute(select(VotoDesign).where(VotoDesign.ip_origem == client_ip))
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
