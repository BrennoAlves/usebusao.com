"""Rotas do painel admin para gerenciar animais em adoção."""

from pathlib import Path as FsPath

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.timeutils import utcnow

from ...database import get_db
from ...models import AnimalAdocao
from .dependencias import ADMIN_PREFIX, get_admin_session, templates

router = APIRouter()

_ADOCAO_UPLOADS_DIR = FsPath(__file__).parent.parent.parent / "static" / "uploads" / "adocao"


def _adocao_redirect(request: Request, fallback_filtro: str = "pendentes") -> RedirectResponse:
    """Redirect back to the adocao list preserving the current filter tab."""
    referer = request.headers.get("referer", "")
    if "/adocao" in referer and "filtro=" in referer:
        return RedirectResponse(url=referer, status_code=303)
    return RedirectResponse(url=f"{ADMIN_PREFIX}/adocao?filtro={fallback_filtro}", status_code=303)


@router.get("/adocao", response_class=HTMLResponse)
async def admin_adocao(
    request: Request,
    page: int = Query(1, ge=1),
    filtro: str = Query("pendentes"),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Lista animais para adoção com filtro por status."""
    limit = 20
    offset = (page - 1) * limit

    # Base query
    conditions = []
    if filtro == "pendentes":
        conditions = [AnimalAdocao.aprovado == False, AnimalAdocao.ativo == True]
    elif filtro == "aprovados":
        conditions = [AnimalAdocao.aprovado == True, AnimalAdocao.ativo == True]
    elif filtro == "removidos":
        conditions = [AnimalAdocao.ativo == False, AnimalAdocao.removido_por == "usuario"]
    elif filtro == "inativos":
        conditions = [
            AnimalAdocao.ativo == False,
            or_(AnimalAdocao.removido_por == None, AnimalAdocao.removido_por != "usuario"),  # noqa: E711
        ]
    else:
        filtro = "pendentes"
        conditions = [AnimalAdocao.aprovado == False, AnimalAdocao.ativo == True]

    count_query = select(func.count(AnimalAdocao.id)).where(*conditions)
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = max(1, (total_items + limit - 1) // limit)

    # Count pendentes for badge
    pendentes_count = (
        await db.execute(
            select(func.count(AnimalAdocao.id)).where(
                AnimalAdocao.aprovado == False, AnimalAdocao.ativo == True
            )
        )
    ).scalar() or 0

    query = (
        select(AnimalAdocao)
        .where(*conditions)
        .order_by(desc(AnimalAdocao.created_at))
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    animais = result.scalars().all()

    return templates.TemplateResponse(
        request,
        "admin/adocao.html",
        {
            "request": request,
            "animais": animais,
            "filtro": filtro,
            "page": page,
            "total_pages": total_pages,
            "total_items": total_items,
            "pendentes_count": pendentes_count,
            "page_title": "Adoção - Admin usebusao.com",
            "active_tab": "adocao",
            "admin_prefix": ADMIN_PREFIX,
        },
    )


@router.post("/adocao/{animal_id}/aprovar")
async def aprovar_animal(
    animal_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Aprova um animal para aparecer no feed público."""
    animal = await db.get(AnimalAdocao, animal_id)
    if not animal:
        raise HTTPException(status_code=404, detail="Animal não encontrado")

    animal.aprovado = True
    await db.commit()

    if "application/json" in request.headers.get("accept", ""):
        return {"success": True}
    return _adocao_redirect(request, "pendentes")


@router.post("/adocao/{animal_id}/rejeitar")
async def rejeitar_animal(
    animal_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Rejeita e exclui um animal (remove fotos do disco)."""
    animal = await db.get(AnimalAdocao, animal_id)
    if not animal:
        raise HTTPException(status_code=404, detail="Animal não encontrado")

    # Remove photos from disk
    for foto_path in animal.fotos:
        full_path = FsPath(__file__).parent.parent.parent / "static" / foto_path
        if full_path.exists():
            full_path.unlink()

    await db.delete(animal)
    await db.commit()

    if "application/json" in request.headers.get("accept", ""):
        return {"success": True}
    return _adocao_redirect(request)


@router.post("/adocao/{animal_id}/desativar")
async def desativar_animal(
    animal_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Desativa um animal (remove do feed sem excluir)."""
    animal = await db.get(AnimalAdocao, animal_id)
    if not animal:
        raise HTTPException(status_code=404, detail="Animal não encontrado")

    animal.ativo = False
    animal.motivo_remocao = "Desativado pelo admin"
    animal.removido_em = utcnow()
    animal.removido_por = "admin"
    await db.commit()

    if "application/json" in request.headers.get("accept", ""):
        return {"success": True}
    return _adocao_redirect(request, "aprovados")


@router.post("/adocao/{animal_id}/reativar")
async def reativar_animal(
    animal_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(get_admin_session),
):
    """Reativa um animal desativado."""
    animal = await db.get(AnimalAdocao, animal_id)
    if not animal:
        raise HTTPException(status_code=404, detail="Animal não encontrado")

    from ...utils.palavras_gestao import gerar_codigo_gestao

    animal.ativo = True
    animal.motivo_remocao = None
    animal.removido_em = None
    animal.removido_por = None
    animal.codigo_gestao = await gerar_codigo_gestao(db)
    await db.commit()

    if "application/json" in request.headers.get("accept", ""):
        return {"success": True}
    return _adocao_redirect(request, "inativos")
