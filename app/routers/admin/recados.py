from fastapi import APIRouter, Depends, Query, HTTPException, Request, Cookie
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Recado
from .dependencias import templates, get_admin_session, ADMIN_PREFIX, verify_session

router = APIRouter()


@router.get("/recados", response_class=HTMLResponse)
async def admin_recados(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Lista recados recebidos com paginação."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    offset = (page - 1) * limit

    # Count total
    count_query = select(func.count(Recado.id))
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = (total_items + limit - 1) // limit

    # Get items
    query = (
        select(Recado)
        .order_by(desc(Recado.created_at))
        .limit(limit)
        .offset(offset)
    )

    result = await db.execute(query)
    recados = result.scalars().all()

    return templates.TemplateResponse(
        "admin/recados.html",
        {
            "request": request,
            "recados": recados,
            "page": page,
            "total_pages": total_pages,
            "total_items": total_items,
            "page_title": "Recados - Admin UseBusao",
            "active_tab": "recados",
            "admin_prefix": ADMIN_PREFIX
        }
    )


@router.post("/recados/{recado_id}/ler")
async def marcar_como_lido(
    recado_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session)
):
    """Marca um recado como lido."""
    recado = await db.get(Recado, recado_id)
    if not recado:
        # Se for AJAX, retorna 404 JSON
        if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
             raise HTTPException(status_code=404, detail="Recado não encontrado")
        raise HTTPException(status_code=404, detail="Recado não encontrado")
    
    recado.lido = True
    await db.commit()
    
    # Resposta Híbrida
    if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
        return {"success": True}
        
    return RedirectResponse(url="/adoado/recados", status_code=303)


@router.post("/recados/{recado_id}/excluir")
async def excluir_recado(
    recado_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session)
):
    """Exclui um recado permanentemente."""
    recado = await db.get(Recado, recado_id)
    if not recado:
        if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
             raise HTTPException(status_code=404, detail="Recado não encontrado")
        raise HTTPException(status_code=404, detail="Recado não encontrado")
    
    await db.delete(recado)
    await db.commit()
    
    if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("accept", ""):
        return {"success": True}
        
    return RedirectResponse(url="/adoado/recados", status_code=303)
