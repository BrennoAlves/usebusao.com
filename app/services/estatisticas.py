"""
Serviço de estatísticas de acesso.

Registra acessos às rotas, calcula estatísticas gerais,
rotas mais populares, acessos por dia e visitantes únicos.
"""

import hashlib
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.timeutils import TZ_SAO_PAULO, agora_sp, utcnow

from ..config import get_settings
from ..constants import Evento404Tipo
from ..models import Acesso, Empresa, Evento404, Rota
from ..utils.cache import cache_1h

# Finais do jogo "Linha 404" (espelha ENDING_SCENES em static/js/404-game.js).
# Serve de lista branca para validar final_id e de rotulos amigaveis no dashboard.
FINAIS_404: dict[str, str] = {
    "final_bom": "Final Bom",
    "final_bom_musical": "Final Bom Musical",
    "final_manifesto": "Final Manifesto",
    "final_secreto_gato": "Final Secreto Gato",
    "final_secreto_moeda": "Final Secreto Moeda",
    "final_barroco": "Final Barroco",
    "final_red_flag_smiths": "Final Red Flag Smiths",
    "final_limbo": "Final Limbo",
}

TZ_UTC = ZoneInfo("UTC")


# ---------------------------------------------------------------------------
# Helpers de tempo (sem estado; monkey-patcháveis nos testes via módulo)
# ---------------------------------------------------------------------------


def _to_utc_naive(dt: datetime) -> datetime:
    """Converte datetime para UTC sem tzinfo (compatível com coluna naive)."""
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(TZ_UTC).replace(tzinfo=None)


def _now_sp() -> datetime:
    """Horário atual em São Paulo (indireção mantida: os testes a monkeypatcham)."""
    return agora_sp()


def _inicio_dia_sp_em_utc_naive(referencia_sp: datetime | None = None) -> datetime:
    """Retorna início do dia local (SP) convertido para UTC naive."""
    ref = referencia_sp or _now_sp()
    inicio_sp = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    return _to_utc_naive(inicio_sp)


def _dia_local_sp_sql(db: AsyncSession, coluna):
    """Expressão SQL que devolve a data local de São Paulo (UTC-3) de um
    timestamp armazenado em UTC, para agrupar (GROUP BY) dentro do banco.

    Usa offset fixo de -3h: o Brasil não tem horário de verão desde 2019.
    O SQLite não traz o banco de fusos completo; se o DST voltar, a virada
    de um dia ficaria 1h deslocada por parte do ano (trade-off consciente).
    """
    if db.bind.dialect.name == "postgresql":
        return func.date(coluna - text("interval '3 hours'"))
    return func.date(coluna, "-3 hours")


# ---------------------------------------------------------------------------
# Funções puras (sem banco)
# ---------------------------------------------------------------------------


def hash_ip(ip: str) -> str:
    """Hash SHA-256 truncado do IP com salt para privacidade (LGPD)."""
    settings = get_settings()
    salted_ip = f"{settings.ip_hash_salt}{ip}"
    return hashlib.sha256(salted_ip.encode()).hexdigest()[:16]


def should_ignore_user_agent(user_agent: str | None) -> bool:
    """
    Decide se um user-agent deve ser ignorado na contagem.

    Bloqueia crawlers, scanners de internet e clientes HTTP de script, mas NÃO
    bloqueia webview de app de mensagem — quem chega por um link do WhatsApp é
    usuário real e tem que contar.

    **Em aberto, de propósito:** o UA ``WhatsApp/2.23.20.0`` puro (sem
    ``Mozilla/``) é o buscador de preview da Meta montando o card, não uma
    pessoa — e é o ``ip_hash`` de maior volume do banco. Continua contando
    porque a decisão de não filtrar app de mensagem é deliberada (há teste que
    a trava); mudar isso altera a série histórica e é chamada do dono.
    """
    if not user_agent:
        return False

    ua_lower = user_agent.lower().strip()

    bots = (
        "bot",
        "spider",
        "crawl",
        "slurp",
        "mediapartners",
        "facebookexternalhit",
        # Scanners de internet e ferramentas de varredura. Achados no banco de
        # produção: CensysInspect aparecia como acesso legítimo e inflava as
        # madrugadas.
        "censys",
        "zgrab",
        "masscan",
        "nuclei",
        "expanse",
        "internetmeasurement",
        "paloaltonetworks",
        "netsystemsresearch",
        "scanner",
        # Clientes HTTP de script — nenhum é navegador de pessoa.
        "python-requests",
        "python-httpx",
        "go-http-client",
        "curl/",
        "wget/",
        "libwww-perl",
        "okhttp",
        "axios/",
        "headlesschrome",
    )
    return any(bot in ua_lower for bot in bots)


def normalizar_origem(origem: str | None) -> str | None:
    """
    Normaliza origem de tráfego para formato seguro.

    Regras:
    - Aceita apenas slug simples: letras minúsculas, números, "_" e "-".
    - Bloqueia URLs/paths e padrões suspeitos (ex.: metadata cloud).
    - Retorna None quando a origem for inválida.
    """
    if not origem:
        return None

    valor = origem.strip().lower()
    if not valor:
        return None

    # Evita payloads de URL/path e padrões comuns de SSRF probing.
    suspeitos = (
        "://",
        "/",
        "\\",
        "?",
        "&",
        "=",
        "%",
        "@",
        ":",
        "169.254.169.254",
        "latest/meta-data",
        "metadata.google.internal",
        "metadata/instance",
        "localhost",
        "127.",
        "::1",
    )
    if any(token in valor for token in suspeitos):
        return None

    valor = re.sub(r"[^a-z0-9_-]+", "_", valor)
    valor = valor.strip("_-")

    if not valor:
        return None
    if len(valor) > 50:
        valor = valor[:50]

    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,49}", valor):
        return None

    return valor


def _calcular_frequencia_por_dias(
    histograma: dict[int, int],
    patamares: tuple[int, ...],
    periodo_dias: int,
) -> dict[str, dict]:
    """Calcula visitantes com frequência mínima de dias distintos no período.

    histograma: mapa {n_dias_distintos: quantidade_de_visitantes}, vindo já
    agregado do banco.
    """
    visitantes_base = sum(histograma.values())
    resultado: dict[str, dict] = {
        "periodo_dias": periodo_dias,
        "visitantes_base": visitantes_base,
    }

    for patamar in sorted(set(patamares)):
        if patamar <= 0:
            continue

        visitantes = sum(qtd for dias, qtd in histograma.items() if dias >= patamar)

        taxa = round((visitantes / visitantes_base) * 100, 1) if visitantes_base > 0 else 0.0
        resultado[f"d{patamar}"] = {
            "dias_minimos": patamar,
            "visitantes": visitantes,
            "taxa": taxa,
        }

    return resultado


# ---------------------------------------------------------------------------
# Funções com banco
# ---------------------------------------------------------------------------


async def registrar_acesso(
    db: AsyncSession,
    rota_id: int | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    origem: str | None = None,
) -> Acesso | None:
    """Registra acesso a uma rota ou página; ignora bots."""
    if should_ignore_user_agent(user_agent):
        return None

    origem_sanitizada = normalizar_origem(origem)

    acesso = Acesso(
        rota_id=rota_id,
        ip_hash=hash_ip(ip) if ip else None,
        user_agent=user_agent[:255] if user_agent else None,
        origem=origem_sanitizada,
    )
    db.add(acesso)
    await db.flush()
    return acesso


async def get_acessos_por_origem(db: AsyncSession, days: int = 30) -> list[dict]:
    """Contagem de acessos agrupada por origem (source)."""
    since = utcnow() - timedelta(days=days)

    query = (
        select(Acesso.origem, func.count(Acesso.id).label("total"))
        .where(Acesso.timestamp >= since, Acesso.origem != None)
        .group_by(Acesso.origem)
        .order_by(desc("total"))
    )

    result = await db.execute(query)

    # Filtra lixo histórico e consolida por origem normalizada.
    acumulado: dict[str, int] = {}
    for row in result.all():
        origem = normalizar_origem(row.origem)
        if not origem:
            continue
        acumulado[origem] = acumulado.get(origem, 0) + int(row.total or 0)

    return [
        {"origem": origem, "total": total}
        for origem, total in sorted(acumulado.items(), key=lambda item: item[1], reverse=True)
    ]


@cache_1h
async def get_rotas_populares(db: AsyncSession, limit: int = 6, days: int = 30) -> list[dict]:
    """Rotas mais acessadas no período, ordenadas por contagem."""
    since = utcnow() - timedelta(days=days)

    total_acessos_col = func.count(Acesso.id).label("total_acessos")

    query = (
        select(
            Rota.id,
            Rota.slug,
            Rota.numero,
            Rota.nome,
            Empresa.nome.label("empresa_nome"),
            Empresa.slug.label("empresa_slug"),
            total_acessos_col,
        )
        .join(Empresa, Rota.empresa_id == Empresa.id)
        .outerjoin(Acesso, Acesso.rota_id == Rota.id)
        .where(Rota.ativa == True, (Acesso.timestamp >= since) | (Acesso.id == None))
        .group_by(Rota.id, Rota.slug, Rota.numero, Rota.nome, Empresa.nome, Empresa.slug)
        .order_by(desc(total_acessos_col))
        .limit(limit)
    )

    result = await db.execute(query)
    rows = result.all()

    return [
        {
            "id": row.id,
            "slug": row.slug,
            "numero": row.numero,
            "nome": row.nome,
            "empresa_nome": row.empresa_nome,
            "empresa_slug": row.empresa_slug,
            "acessos": row.total_acessos or 0,
        }
        for row in rows
    ]


async def get_estatisticas_gerais(db: AsyncSession) -> dict:
    """Estatísticas gerais para o painel admin."""
    now_sp = _now_sp()
    hoje = _inicio_dia_sp_em_utc_naive(now_sp)
    semana = _to_utc_naive(now_sp - timedelta(days=7))
    mes = _to_utc_naive(now_sp - timedelta(days=30))

    total_acessos = (await db.execute(select(func.count(Acesso.id)))).scalar() or 0

    acessos_hoje = (
        await db.execute(select(func.count(Acesso.id)).where(Acesso.timestamp >= hoje))
    ).scalar() or 0

    acessos_semana = (
        await db.execute(select(func.count(Acesso.id)).where(Acesso.timestamp >= semana))
    ).scalar() or 0

    acessos_mes = (
        await db.execute(select(func.count(Acesso.id)).where(Acesso.timestamp >= mes))
    ).scalar() or 0

    rotas_unicas_hoje = (
        await db.execute(
            select(func.count(func.distinct(Acesso.rota_id))).where(Acesso.timestamp >= hoje)
        )
    ).scalar() or 0

    visitantes_unicos_hoje = (
        await db.execute(
            select(func.count(func.distinct(Acesso.ip_hash))).where(
                Acesso.timestamp >= hoje, Acesso.ip_hash != None
            )
        )
    ).scalar() or 0

    return {
        "total_acessos": total_acessos,
        "acessos_hoje": acessos_hoje,
        "acessos_semana": acessos_semana,
        "acessos_mes": acessos_mes,
        "rotas_unicas_hoje": rotas_unicas_hoje,
        "visitantes_unicos_hoje": visitantes_unicos_hoje,
    }


async def get_acessos_por_dia(db: AsyncSession, days: int = 7) -> list[dict]:
    """Contagem de acessos por dia (agregado no banco via GROUP BY)."""
    since = _to_utc_naive(_now_sp() - timedelta(days=days))
    dia = _dia_local_sp_sql(db, Acesso.timestamp)
    query = (
        select(dia.label("data"), func.count(Acesso.id).label("acessos"))
        .where(Acesso.timestamp >= since)
        .group_by(dia)
        .order_by(dia)
    )
    result = await db.execute(query)
    return [{"data": str(row.data), "acessos": int(row.acessos)} for row in result.all()]


async def get_visitantes_por_dia(db: AsyncSession, days: int = 7) -> list[dict]:
    """Visitantes únicos por dia (ip_hash distinto), agregado no banco."""
    since = _to_utc_naive(_now_sp() - timedelta(days=days))
    dia = _dia_local_sp_sql(db, Acesso.timestamp)
    query = (
        select(dia.label("data"), func.count(func.distinct(Acesso.ip_hash)).label("visitantes"))
        .where(Acesso.timestamp >= since, Acesso.ip_hash != None)
        .group_by(dia)
        .order_by(dia)
    )
    result = await db.execute(query)
    return [{"data": str(row.data), "visitantes": int(row.visitantes)} for row in result.all()]


async def get_reincidencia_visitantes(
    db: AsyncSession,
    patamares: tuple[int, ...] = (2, 7, 14, 30),
    periodo_dias: int = 30,
) -> dict[str, dict]:
    """
    Frequência de retorno por visitante (ip_hash), em dias distintos.

    Exemplo: d7 = visitantes que acessaram em pelo menos 7 dias diferentes
    dentro do período analisado.
    """
    patamares_validos = tuple(sorted({patamar for patamar in patamares if patamar > 0}))
    if not patamares_validos or periodo_dias <= 0:
        return {"periodo_dias": periodo_dias, "visitantes_base": 0}

    hoje_sp = _now_sp().date()
    inicio_periodo = hoje_sp - timedelta(days=periodo_dias - 1)
    inicio_sp = datetime(
        year=inicio_periodo.year,
        month=inicio_periodo.month,
        day=inicio_periodo.day,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
        tzinfo=TZ_SAO_PAULO,
    )
    since = _to_utc_naive(inicio_sp)

    # Nível 1: dias locais distintos por visitante (agregado no banco).
    dia = _dia_local_sp_sql(db, Acesso.timestamp)
    por_visitante = (
        select(func.count(func.distinct(dia)).label("dias"))
        .where(Acesso.timestamp >= since, Acesso.ip_hash != None)
        .group_by(Acesso.ip_hash)
        .subquery()
    )
    # Nível 2: histograma {n_dias: quantos visitantes} — poucas linhas, nunca milhares.
    hist_query = select(por_visitante.c.dias, func.count().label("visitantes")).group_by(
        por_visitante.c.dias
    )
    rows = (await db.execute(hist_query)).all()
    histograma = {int(dias): int(visitantes) for dias, visitantes in rows}

    return _calcular_frequencia_por_dias(
        histograma=histograma,
        patamares=patamares_validos,
        periodo_dias=periodo_dias,
    )


async def get_top_rotas(db: AsyncSession, limit: int = 10, days: int = 30) -> list[dict]:
    """Ranking de rotas por acessos no período, para o painel admin."""
    since = utcnow() - timedelta(days=days)

    total_acessos_col = func.count(Acesso.id).label("total_acessos")

    query = (
        select(
            Rota.id,
            Rota.slug,
            Rota.numero,
            Rota.nome,
            Empresa.nome.label("empresa_nome"),
            total_acessos_col,
        )
        .join(Empresa, Rota.empresa_id == Empresa.id)
        .join(Acesso, Acesso.rota_id == Rota.id)
        .where(Acesso.timestamp >= since)
        .group_by(Rota.id, Rota.slug, Rota.numero, Rota.nome, Empresa.nome)
        .order_by(desc(total_acessos_col))
        .limit(limit)
    )

    result = await db.execute(query)
    rows = result.all()

    return [
        {
            "id": row.id,
            "slug": row.slug,
            "numero": row.numero,
            "nome": row.nome,
            "empresa_nome": row.empresa_nome,
            "acessos": row.total_acessos,
        }
        for row in rows
    ]


async def get_top_rotas_total(db: AsyncSession, limit: int = 10) -> list[dict]:
    """Ranking histórico de rotas — todos os acessos sem filtro de data."""
    total_acessos_col = func.count(Acesso.id).label("total_acessos")

    query = (
        select(
            Rota.id,
            Rota.slug,
            Rota.numero,
            Rota.nome,
            Empresa.nome.label("empresa_nome"),
            total_acessos_col,
        )
        .join(Empresa, Rota.empresa_id == Empresa.id)
        .join(Acesso, Acesso.rota_id == Rota.id)
        .group_by(Rota.id, Rota.slug, Rota.numero, Rota.nome, Empresa.nome)
        .order_by(desc(total_acessos_col))
        .limit(limit)
    )

    result = await db.execute(query)
    rows = result.all()

    return [
        {
            "id": row.id,
            "slug": row.slug,
            "numero": row.numero,
            "nome": row.nome,
            "empresa_nome": row.empresa_nome,
            "acessos": row.total_acessos,
        }
        for row in rows
    ]


async def get_totais_globais(db: AsyncSession) -> dict:
    """Contadores globais históricos: total de acessos e visitantes únicos."""
    total_acessos = (await db.execute(select(func.count(Acesso.id)))).scalar() or 0

    visitantes_unicos = (
        await db.execute(
            select(func.count(func.distinct(Acesso.ip_hash))).where(Acesso.ip_hash != None)
        )
    ).scalar() or 0

    return {
        "total_acessos": total_acessos,
        "visitantes_unicos": visitantes_unicos,
    }


async def registrar_evento_404(
    db: AsyncSession,
    tipo: str,
    final_id: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> Evento404 | None:
    """Registra evento de engajamento da página 404/jogo.

    Ignora bots e descarta eventos inválidos (tipo fora do enum ou final_id
    fora da lista branca dos finais). Retorna None quando o evento é descartado.
    """
    if should_ignore_user_agent(user_agent):
        return None

    if tipo not in {t.value for t in Evento404Tipo}:
        return None

    # final_id só faz sentido para jogo_final e precisa ser um final conhecido.
    if tipo == Evento404Tipo.JOGO_FINAL.value:
        if final_id not in FINAIS_404:
            return None
    else:
        final_id = None

    evento = Evento404(
        tipo=tipo,
        final_id=final_id,
        ip_hash=hash_ip(ip) if ip else None,
        user_agent=user_agent[:255] if user_agent else None,
    )
    db.add(evento)
    await db.flush()
    return evento


async def get_estatisticas_404(db: AsyncSession, days: int = 30) -> dict:
    """Agrega o engajamento da página 404/jogo para o dashboard.

    Retorna contagens de views, inícios e finais no período, taxas de
    engajamento/conclusão e a distribuição dos 8 finais alcançados.
    """
    since = _to_utc_naive(_now_sp() - timedelta(days=days))

    async def _contar(tipo: str) -> int:
        return (
            await db.execute(
                select(func.count(Evento404.id)).where(
                    Evento404.tipo == tipo, Evento404.timestamp >= since
                )
            )
        ).scalar() or 0

    views = await _contar(Evento404Tipo.VIEW.value)
    jogo_inicios = await _contar(Evento404Tipo.JOGO_INICIO.value)
    jogo_finais = await _contar(Evento404Tipo.JOGO_FINAL.value)

    # Distribuição por final (apenas finais conhecidos), inclui os zerados.
    distrib_query = (
        select(Evento404.final_id, func.count(Evento404.id).label("total"))
        .where(
            Evento404.tipo == Evento404Tipo.JOGO_FINAL.value,
            Evento404.timestamp >= since,
            Evento404.final_id != None,
        )
        .group_by(Evento404.final_id)
    )
    contagem_por_final = {
        row.final_id: int(row.total or 0) for row in (await db.execute(distrib_query)).all()
    }
    distribuicao_finais = [
        {"final_id": fid, "label": label, "total": contagem_por_final.get(fid, 0)}
        for fid, label in FINAIS_404.items()
    ]
    distribuicao_finais.sort(key=lambda item: item["total"], reverse=True)

    taxa_engajamento = round((jogo_inicios / views) * 100, 1) if views > 0 else 0.0
    taxa_conclusao = round((jogo_finais / jogo_inicios) * 100, 1) if jogo_inicios > 0 else 0.0

    return {
        "views": views,
        "jogo_inicios": jogo_inicios,
        "jogo_finais": jogo_finais,
        "taxa_engajamento": taxa_engajamento,
        "taxa_conclusao": taxa_conclusao,
        "distribuicao_finais": distribuicao_finais,
    }
