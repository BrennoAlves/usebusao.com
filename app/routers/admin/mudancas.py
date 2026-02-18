"""
Página de revisão de mudanças de horários.

Permite auditar alterações registradas em `mudancas_horarios`,
com filtros por empresa, rota, tipo e período.
"""
from datetime import datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...constants import get_dia_nome
from ...database import get_db
from ...models import Empresa, MudancaHorario, Rota
from .dependencias import ADMIN_PREFIX, templates, verify_session

router = APIRouter()


def _parse_optional_int(value: str | None) -> int | None:
    """Converte query string opcional para inteiro, aceitando vazio."""
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned == "":
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Parâmetro inteiro inválido") from exc


@router.get("/mudancas", response_class=HTMLResponse)
async def admin_mudancas(
    request: Request,
    page: int = Query(1, ge=1),
    empresa_id: str | None = Query(None),
    rota_id: str | None = Query(None),
    tipo: str | None = Query(None, pattern="^(adicao|remocao|alteracao)$"),
    days: int = Query(7, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Lista mudanças de horários com filtros para revisão operacional."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    empresa_id_value = _parse_optional_int(empresa_id)
    rota_id_value = _parse_optional_int(rota_id)
    tipo_value = (tipo or "").strip()
    since = datetime.utcnow() - timedelta(days=days)

    query = (
        select(MudancaHorario)
        .options(selectinload(MudancaHorario.rota).selectinload(Rota.empresa))
        .where(MudancaHorario.data >= since)
    )

    if empresa_id_value:
        query = query.join(MudancaHorario.rota).where(Rota.empresa_id == empresa_id_value)
    if rota_id_value:
        query = query.where(MudancaHorario.rota_id == rota_id_value)
    if tipo_value:
        query = query.where(MudancaHorario.tipo == tipo_value)

    query = query.order_by(MudancaHorario.data.desc())

    limit = 30
    offset = (page - 1) * limit
    count_query = select(func.count()).select_from(query.subquery())
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = max(1, (total_items + limit - 1) // limit)
    mudancas = (await db.execute(query.limit(limit).offset(offset))).scalars().all()

    empresas = (await db.execute(select(Empresa).order_by(Empresa.nome))).scalars().all()
    rotas = []
    if empresa_id_value:
        rotas = (
            await db.execute(
                select(Rota)
                .where(Rota.empresa_id == empresa_id_value)
                .order_by(Rota.numero, Rota.nome)
            )
        ).scalars().all()

    filtros = {"days": days}
    if empresa_id_value is not None:
        filtros["empresa_id"] = str(empresa_id_value)
    if rota_id_value is not None:
        filtros["rota_id"] = str(rota_id_value)
    if tipo_value:
        filtros["tipo"] = tipo_value
    filtros_querystring = urlencode(filtros)

    return templates.TemplateResponse(
        "admin/mudancas.html",
        {
            "request": request,
            "mudancas": mudancas,
            "empresas": empresas,
            "rotas": rotas,
            "page": page,
            "total_pages": total_pages,
            "total_items": total_items,
            "current_empresa_id": empresa_id_value,
            "current_rota_id": rota_id_value,
            "current_tipo": tipo_value,
            "current_days": days,
            "filtros_querystring": filtros_querystring,
            "get_dia_nome": get_dia_nome,
            "page_title": "Revisão de Mudanças - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        },
    )

