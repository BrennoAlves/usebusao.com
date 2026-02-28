"""
Páginas do dashboard e problemas do painel administrativo.

Renderiza o dashboard principal com estatísticas, gráficos e alertas,
além da página de gerenciamento de problemas reportados.
"""
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Cookie, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...database import get_db
from ...models import Empresa, Rota, Horario, LogExecucao, ProblemaRota, SyncLog
from ...services.estatisticas import EstatisticasService
from ...services.scheduler import get_scheduler
from .dependencias import ADMIN_PREFIX, templates, verify_session

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Dashboard principal do admin com estatísticas e gráficos."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Contadores básicos
    empresas_count = (await db.execute(select(func.count(Empresa.id)))).scalar() or 0
    rotas_count = (await db.execute(select(func.count(Rota.id)))).scalar() or 0
    horarios_count = (await db.execute(select(func.count(Horario.id)))).scalar() or 0

    # Estatísticas de acesso
    estatisticas_service = EstatisticasService(db)
    estatisticas_acessos = await estatisticas_service.get_estatisticas_gerais()
    top_rotas = await estatisticas_service.get_top_rotas(limit=10, days=30)
    top_rotas_total = await estatisticas_service.get_top_rotas_total(limit=10)
    totais_globais = await estatisticas_service.get_totais_globais()
    acessos_por_dia = await estatisticas_service.get_acessos_por_dia(days=7)
    visitantes_por_dia = await estatisticas_service.get_visitantes_por_dia(days=7)
    acessos_por_origem = await estatisticas_service.get_acessos_por_origem(days=30)
    reincidencia_visitantes = await estatisticas_service.get_reincidencia_visitantes(
        patamares=(2, 7, 14, 30),
        periodo_dias=30,
    )

    # Últimas 10 execuções de scraping
    logs_query = select(LogExecucao).order_by(LogExecucao.timestamp.desc()).limit(10)
    logs = (await db.execute(logs_query)).scalars().all()

    # Contadores de sucesso/erro dos últimos 7 dias
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    success_count = (await db.execute(
        select(func.count(LogExecucao.id)).where(
            LogExecucao.status == "success",
            LogExecucao.timestamp >= seven_days_ago
        )
    )).scalar() or 0
    error_count = (await db.execute(
        select(func.count(LogExecucao.id)).where(
            LogExecucao.status == "error",
            LogExecucao.timestamp >= seven_days_ago
        )
    )).scalar() or 0

    # Últimos 5 problemas reportados
    problemas_query = (
        select(ProblemaRota)
        .options(selectinload(ProblemaRota.rota))
        .order_by(ProblemaRota.data_criacao.desc())
        .limit(5)
    )
    ultimos_problemas = (await db.execute(problemas_query)).scalars().all()

    # Alertas de sync
    sync_logs_query = (
        select(SyncLog)
        .order_by(SyncLog.created_at.desc())
        .limit(10)
    )
    sync_logs = (await db.execute(sync_logs_query)).scalars().all()

    # Info do scheduler
    scheduler = get_scheduler()
    next_scraping = None
    if scheduler.running:
        job = scheduler.get_job("daily_scraping")
        if job:
            next_scraping = job.next_run_time

    return templates.TemplateResponse(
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
            "next_scraping": next_scraping,
            "logs": logs,
            "ultimos_problemas": ultimos_problemas,
            "sync_logs": sync_logs,
            "page_title": "Dashboard - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        }
    )


@router.get("/problemas", response_class=HTMLResponse)
async def admin_problemas(
    request: Request,
    page: int = Query(1, ge=1),
    status: str = Query("pendentes", pattern="^(todos|pendentes|resolvidos)$"),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Lista de problemas reportados com filtro e paginação."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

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
        "admin/problemas.html",
        {
            "request": request,
            "problemas": problemas,
            "page": page,
            "total_pages": total_pages,
            "status": status,
            "page_title": "Reportes de Erros - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        }
    )
