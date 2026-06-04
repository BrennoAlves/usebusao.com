"""
Router para geração de cartazes e materiais de divulgação.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from .dependencias import ADMIN_PREFIX, get_admin_session, templates

router = APIRouter()


@router.get("/cartaz", response_class=HTMLResponse)
async def admin_cartaz(
    request: Request,
    _: bool = Depends(get_admin_session),
):
    """Renderiza o cartaz A4 para impressão."""

    return templates.TemplateResponse(
        request,
        "admin/cartaz.html",
        {
            "request": request,
        }
    )
