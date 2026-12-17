from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Recado
from .dependencias import ADMIN_PREFIX, get_admin_session, templates

router = APIRouter()


@router.get("/recados", response_class=HTMLResponse)
async def admin_recados(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = 20,
    filtro: str = Query("todos", pattern="^(todos|suspeitos|limpos)$"),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Lista recados recebidos com paginação e filtro de suspeitos."""

    offset = (page - 1) * limit

    base = select(Recado)
    if filtro == "suspeitos":
        base = base.where(Recado.suspeito.is_(True))
    elif filtro == "limpos":
        base = base.where(Recado.suspeito.is_(False))

    total_items = (
        await db.execute(select(func.count()).select_from(base.subquery()))
    ).scalar() or 0
    total_pages = (total_items + limit - 1) // limit

    # Contador de suspeitos para o cabeçalho/aba.
    suspeitos_count = (
        await db.execute(select(func.count(Recado.id)).where(Recado.suspeito.is_(True)))
    ).scalar() or 0

    query = base.order_by(desc(Recado.created_at)).limit(limit).offset(offset)
    recados = (await db.execute(query)).scalars().all()

    return templates.TemplateResponse(
        request,
        "admin/recados.html",
        {
            "request": request,
            "recados": recados,
            "page": page,
            "total_pages": total_pages,
            "total_items": total_items,
            "suspeitos_count": int(suspeitos_count),
            "filtro": filtro,
            "page_title": "Recados - Admin usebusao.com",
            "active_tab": "recados",
            "admin_prefix": ADMIN_PREFIX,
        },
    )


@router.post("/recados/{recado_id}/ler")
async def marcar_como_lido(
    recado_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Marca um recado como lido."""
    recado = await db.get(Recado, recado_id)
    if not recado:
        # Se for AJAX, retorna 404 JSON
        if request.headers.get(
            "x-requested-with"
        ) == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
            raise HTTPException(status_code=404, detail="Recado não encontrado")
        raise HTTPException(status_code=404, detail="Recado não encontrado")

    recado.lido = True
    await db.commit()

    # Resposta Híbrida
    if request.headers.get(
        "x-requested-with"
    ) == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
        return {"success": True}

    return RedirectResponse(url="/adoado/recados", status_code=303)


@router.post("/recados/{recado_id}/excluir")
async def excluir_recado(
    recado_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Exclui um recado permanentemente."""
    recado = await db.get(Recado, recado_id)
    if not recado:
        if request.headers.get(
            "x-requested-with"
        ) == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
            raise HTTPException(status_code=404, detail="Recado não encontrado")
        raise HTTPException(status_code=404, detail="Recado não encontrado")

    await db.delete(recado)
    await db.commit()

    if request.headers.get(
        "x-requested-with"
    ) == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
        return {"success": True}

    return RedirectResponse(url="/adoado/recados", status_code=303)
