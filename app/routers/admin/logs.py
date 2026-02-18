"""
Página de logs do painel administrativo.

Exibe o histórico de execuções (scraping, atualizações, etc.)
com filtros por empresa e status, e paginação.
"""
from datetime import datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...database import get_db
from ...models import Empresa, LogExecucao
from .dependencias import ADMIN_PREFIX, templates, verify_session

router = APIRouter()


def _parse_optional_int(value: str | None) -> int | None:
    """Converte inteiro opcional vindo de query string, aceitando vazio."""
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned == "":
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Parâmetro inteiro inválido") from exc


@router.get("/logs", response_class=HTMLResponse)
async def admin_logs(
    request: Request,
    page: int = Query(1, ge=1),
    empresa_id: str | None = Query(None),
    status: str | None = Query(None, pattern="^(success|error|warning)$"),
    operacao: str | None = Query(None),
    days: int = Query(30, ge=1, le=90),
    only_with_changes: int = Query(0, ge=0, le=1),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Página de logs do sistema com filtros e paginação."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    empresa_id_value = _parse_optional_int(empresa_id)
    status_value = (status or "").strip()
    operacao_value = (operacao or "").strip()
    only_with_changes_value = only_with_changes == 1
    since = datetime.utcnow() - timedelta(days=days)

    # Query base com eager-load da empresa
    query = (
        select(LogExecucao)
        .options(selectinload(LogExecucao.empresa))
        .where(LogExecucao.timestamp >= since)
    )

    # Filtros opcionais
    if empresa_id_value:
        query = query.where(LogExecucao.empresa_id == empresa_id_value)
    if status_value:
        query = query.where(LogExecucao.status == status_value)
    if operacao_value:
        query = query.where(LogExecucao.operacao == operacao_value)
    if only_with_changes_value:
        query = query.where(
            (func.coalesce(LogExecucao.rotas_atualizadas, 0) > 0) |
            (func.coalesce(LogExecucao.horarios_atualizados, 0) > 0)
        )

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

    # Operações disponíveis para filtro
    operacoes = (
        await db.execute(
            select(LogExecucao.operacao)
            .where(LogExecucao.timestamp >= since)
            .distinct()
            .order_by(LogExecucao.operacao)
        )
    ).scalars().all()

    filtros = {
        "days": days,
    }
    if empresa_id_value is not None:
        filtros["empresa_id"] = str(empresa_id_value)
    if status_value:
        filtros["status"] = status_value
    if operacao_value:
        filtros["operacao"] = operacao_value
    if only_with_changes_value:
        filtros["only_with_changes"] = "1"
    filtros_querystring = urlencode(filtros)

    return templates.TemplateResponse(
        "admin/logs.html",
        {
            "request": request,
            "logs": logs,
            "empresas": empresas,
            "operacoes": operacoes,
            "page": page,
            "total_pages": total_pages,
            "current_empresa_id": empresa_id_value,
            "current_status": status_value,
            "current_operacao": operacao_value,
            "current_days": days,
            "current_only_with_changes": only_with_changes_value,
            "filtros_querystring": filtros_querystring,
            "page_title": "Logs do Sistema - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        },
    )
