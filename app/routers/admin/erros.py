"""
Página de erros da aplicação no painel admin.

Mostra as falhas silenciosas registradas por ``registrar_erro`` (contato,
Turnstile, notificações etc.), agrupadas por contexto+mensagem com contador,
para correção proativa — sem depender de alguém relatar.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import ErroApp
from .dependencias import ADMIN_PREFIX, get_admin_session, templates

router = APIRouter()


@router.get("/erros", response_class=HTMLResponse)
async def admin_erros(
    request: Request,
    page: int = Query(1, ge=1),
    mostrar: str = Query("abertos", pattern="^(abertos|todos|resolvidos)$"),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Lista erros da aplicação, mais recentes primeiro."""
    limit = 30
    offset = (page - 1) * limit

    query = select(ErroApp)
    if mostrar == "abertos":
        query = query.where(ErroApp.resolvido.is_(False))
    elif mostrar == "resolvidos":
        query = query.where(ErroApp.resolvido.is_(True))

    count_query = select(func.count()).select_from(query.subquery())
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = max(1, (total_items + limit - 1) // limit)

    erros = (
        await db.execute(
            query.order_by(desc(ErroApp.ultima_em)).limit(limit).offset(offset)
        )
    ).scalars().all()

    abertos_count = (
        await db.execute(
            select(func.count(ErroApp.id)).where(ErroApp.resolvido.is_(False))
        )
    ).scalar() or 0

    return templates.TemplateResponse(
        request,
        "admin/erros.html",
        {
            "request": request,
            "erros": erros,
            "page": page,
            "total_pages": total_pages,
            "total_items": total_items,
            "abertos_count": int(abertos_count),
            "mostrar": mostrar,
            "page_title": "Erros da Aplicação - Admin UseBusao",
            "active_tab": "erros",
            "admin_prefix": ADMIN_PREFIX,
        },
    )


@router.post("/erros/{erro_id}/resolver")
async def resolver_erro(
    erro_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Marca um erro como resolvido (some da lista de abertos)."""
    erro = await db.get(ErroApp, erro_id)
    if not erro:
        raise HTTPException(status_code=404, detail="Erro não encontrado")
    erro.resolvido = True
    await db.commit()

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return {"success": True}
    return RedirectResponse(url=f"{ADMIN_PREFIX}/erros", status_code=303)


@router.post("/erros/limpar-resolvidos")
async def limpar_resolvidos(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Apaga definitivamente os erros já marcados como resolvidos."""
    from sqlalchemy import delete

    await db.execute(delete(ErroApp).where(ErroApp.resolvido.is_(True)))
    await db.commit()

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return {"success": True}
    return RedirectResponse(url=f"{ADMIN_PREFIX}/erros", status_code=303)
