"""
Páginas do dashboard e problemas do painel administrativo.

Renderiza o dashboard principal com estatísticas, gráficos e alertas,
além da página de gerenciamento de problemas reportados.
"""

from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.timeutils import utcnow

from ...database import get_db
from ...models import (
    Empresa,
    Horario,
    LogExecucao,
    ProblemaRota,
    Rota,
    VotoDesign,
)
from ...services.estatisticas import (
    get_acessos_por_dia,
    get_acessos_por_origem,
    get_estatisticas_404,
    get_estatisticas_gerais,
    get_reincidencia_visitantes,
    get_top_rotas,
    get_top_rotas_total,
    get_totais_globais,
    get_visitantes_por_dia,
)
from ...services.scheduler import get_scheduler
from .dependencias import ADMIN_PREFIX, get_admin_session, templates

router = APIRouter()

_PERIODOS_VALIDOS = {7, 30, 90, 0}
_PERIODO_LABELS = {7: "7 dias", 30: "30 dias", 90: "90 dias", 0: "Todo período"}


@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    periodo: int = Query(30),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Dashboard principal do admin com estatísticas e gráficos."""
    if periodo not in _PERIODOS_VALIDOS:
        periodo = 30

    # Para "todo período", usar número grande (efetivamente sem filtro)
    days = periodo if periodo > 0 else 9999

    # Contadores básicos
    empresas_count = (await db.execute(select(func.count(Empresa.id)))).scalar() or 0
    rotas_count = (await db.execute(select(func.count(Rota.id)))).scalar() or 0
    horarios_count = (await db.execute(select(func.count(Horario.id)))).scalar() or 0

    # Estatísticas de acesso
    estatisticas_acessos = await get_estatisticas_gerais(db)
    top_rotas = await get_top_rotas(db, limit=10, days=days)
    top_rotas_total = await get_top_rotas_total(db, limit=10)
    totais_globais = await get_totais_globais(db)
    acessos_por_dia = await get_acessos_por_dia(db, days=days)
    visitantes_por_dia = await get_visitantes_por_dia(db, days=days)
    acessos_por_origem = await get_acessos_por_origem(db, days=days)
    reincidencia_visitantes = await get_reincidencia_visitantes(
        db,
        patamares=(2, 7, 14, 30),
        periodo_dias=min(days, 365),
    )
    estatisticas_404 = await get_estatisticas_404(db, days=days)

    # Últimas 10 execuções de scraping
    logs_query = select(LogExecucao).order_by(LogExecucao.timestamp.desc()).limit(10)
    logs = (await db.execute(logs_query)).scalars().all()

    # Contadores de sucesso/erro dos últimos 7 dias
    seven_days_ago = utcnow() - timedelta(days=7)
    success_count = (
        await db.execute(
            select(func.count(LogExecucao.id)).where(
                LogExecucao.status == "success", LogExecucao.timestamp >= seven_days_ago
            )
        )
    ).scalar() or 0
    error_count = (
        await db.execute(
            select(func.count(LogExecucao.id)).where(
                LogExecucao.status == "error", LogExecucao.timestamp >= seven_days_ago
            )
        )
    ).scalar() or 0

    # Últimos 5 problemas reportados
    problemas_query = (
        select(ProblemaRota)
        .options(selectinload(ProblemaRota.rota))
        .order_by(ProblemaRota.data_criacao.desc())
        .limit(5)
    )
    ultimos_problemas = (await db.execute(problemas_query)).scalars().all()

    # Alertas: execuções recentes que não deram certo (a tabela abaixo mostra todas).
    # A janela de 7 dias é essencial: sem ela uma falha antiga fica pendurada no
    # painel para sempre, parecendo atual, e o alerta perde o sentido.
    alertas_query = (
        select(LogExecucao)
        .where(LogExecucao.status != "success", LogExecucao.timestamp >= seven_days_ago)
        .order_by(LogExecucao.timestamp.desc())
        .limit(10)
    )
    alertas = (await db.execute(alertas_query)).scalars().all()

    # Votação do redesign (gostou / não gostou)
    votos_gostou = (
        await db.execute(
            select(func.count(VotoDesign.id)).where(VotoDesign.gostou == True)  # noqa: E712
        )
    ).scalar() or 0
    votos_nao = (
        await db.execute(
            select(func.count(VotoDesign.id)).where(VotoDesign.gostou == False)  # noqa: E712
        )
    ).scalar() or 0
    votos_total = votos_gostou + votos_nao
    votos_design = {
        "gostou": votos_gostou,
        "nao_gostou": votos_nao,
        "total": votos_total,
        "pct_gostou": round(votos_gostou / votos_total * 100) if votos_total else 0,
    }

    # Info do scheduler
    scheduler = get_scheduler()
    next_scraping = None
    if scheduler.running:
        job = scheduler.get_job("daily_scraping")
        if job:
            next_scraping = job.next_run_time

    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {
            "request": request,
            "stats": {
                "empresas": empresas_count,
                "rotas": rotas_count,
                "horarios": horarios_count,
                "success_7d": success_count,
                "errors_7d": error_count,
            },
            "acessos": estatisticas_acessos,
            "top_rotas": top_rotas,
            "top_rotas_total": top_rotas_total,
            "totais_globais": totais_globais,
            "acessos_por_dia": acessos_por_dia,
            "visitantes_por_dia": visitantes_por_dia,
            "acessos_por_origem": acessos_por_origem,
            "reincidencia_visitantes": reincidencia_visitantes,
            "estatisticas_404": estatisticas_404,
            "next_scraping": next_scraping,
            "votos_design": votos_design,
            "logs": logs,
            "ultimos_problemas": ultimos_problemas,
            "alertas": alertas,
            "periodo": periodo,
            "periodo_label": _PERIODO_LABELS[periodo],
            "page_title": "Dashboard - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        },
    )


@router.get("/problemas", response_class=HTMLResponse)
async def admin_problemas(
    request: Request,
    page: int = Query(1, ge=1),
    status: str = Query("pendentes", pattern="^(todos|pendentes|resolvidos)$"),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Lista de problemas reportados com filtro e paginação."""

    # Query base
    query = select(ProblemaRota).options(selectinload(ProblemaRota.rota))

    # Filtro por status
    if status == "pendentes":
        query = query.where(ProblemaRota.resolvido == False)
    elif status == "resolvidos":
        query = query.where(ProblemaRota.resolvido == True)

    # Ordenação
    query = query.order_by(ProblemaRota.data_criacao.desc())

    # Paginação
    limit = 20
    offset = (page - 1) * limit

    # Total para paginação
    count_query = select(func.count()).select_from(query.subquery())
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = (total_items + limit - 1) // limit

    # Buscar itens
    query = query.limit(limit).offset(offset)
    problemas = (await db.execute(query)).scalars().all()

    return templates.TemplateResponse(
        request,
        "admin/problemas.html",
        {
            "request": request,
            "problemas": problemas,
            "page": page,
            "total_pages": total_pages,
            "status": status,
            "page_title": "Reportes de Erros - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        },
    )
