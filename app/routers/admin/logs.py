"""
Página de logs do painel administrativo.

Exibe o histórico de execuções (scraping, atualizações, etc.)
com filtros por empresa e status, e paginação.
"""
from fastapi import APIRouter, Cookie, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...database import get_db
from ...models import Empresa, LogExecucao
from .dependencias import ADMIN_PREFIX, templates, verify_session

router = APIRouter()


@router.get("/logs", response_class=HTMLResponse)
async def admin_logs(
    request: Request,
    page: int = Query(1, ge=1),
    empresa_id: int | None = Query(None),
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Página de logs do sistema com filtros e paginação."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Query base com eager-load da empresa
    query = select(LogExecucao).options(selectinload(LogExecucao.empresa))

    # Filtros opcionais
    if empresa_id:
        query = query.where(LogExecucao.empresa_id == empresa_id)
    if status:
        query = query.where(LogExecucao.status == status)

    # Ordenação: mais recente primeiro
    query = query.order_by(LogExecucao.timestamp.desc())

    # Paginação
    limit = 20
    offset = (page - 1) * limit

    count_query = select(func.count()).select_from(query.subquery())
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = max(1, (total_items + limit - 1) // limit)

    logs = (await db.execute(query.limit(limit).offset(offset))).scalars().all()

    # Empresas para o filtro select
    empresas = (
        await db.execute(select(Empresa).order_by(Empresa.nome))
    ).scalars().all()

    return templates.TemplateResponse(
        "admin/logs.html",
        {
            "request": request,
            "logs": logs,
            "empresas": empresas,
            "page": page,
            "total_pages": total_pages,
            "current_empresa_id": empresa_id,
            "current_status": status or "",
            "page_title": "Logs do Sistema - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        },
    )
