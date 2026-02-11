"""
Router para geração de cartazes e materiais de divulgação.
"""
from fastapi import APIRouter, Cookie, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .dependencias import ADMIN_PREFIX, templates, verify_session

router = APIRouter()


@router.get("/cartaz", response_class=HTMLResponse)
async def admin_cartaz(
    request: Request,
    admin_token: str | None = Cookie(None)
):
    """Renderiza o cartaz A4 para impressão."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    return templates.TemplateResponse(
        "admin/cartaz.html",
        {
            "request": request,
        }
    )
