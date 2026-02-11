"""
Rotas de autenticação do painel administrativo.

Gerencia login, logout e redirecionamento de sessões
para o painel admin do UseBusao.
"""
from fastapi import APIRouter, Cookie, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .dependencias import (
    ADMIN_PREFIX,
    check_login_rate_limit,
    clear_login_attempts,
    create_session,
    invalidate_session,
    record_login_attempt,
    settings,
    templates,
    verify_session,
)

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
async def admin_login_page(request: Request, error: str = ""):
    """Página de login do admin."""
    return templates.TemplateResponse(
        "admin/login.html",
        {
            "request": request,
            "error": error,
            "page_title": "Login - usebusao.com",
            "admin_prefix": ADMIN_PREFIX
        }
    )


@router.post("/login")
async def admin_login(request: Request, passkey: str = Form(...)):
    """Processa login do admin com rate limiting."""
    client_ip = request.client.host if request.client else "unknown"

    # Verifica rate limit
    if not check_login_rate_limit(client_ip):
        return RedirectResponse(
            url=f"{ADMIN_PREFIX}/login?error=Muitas tentativas. Aguarde 15 minutos.",
            status_code=303
        )

    if passkey == settings.admin_api_key:
        # Bloqueia login se admin key é o valor padrão em produção
        if settings.admin_api_key == "change-me-in-production" and not settings.debug:
            return RedirectResponse(
                url=f"{ADMIN_PREFIX}/login?error=Admin não configurado. Defina ADMIN_API_KEY no .env.",
                status_code=303
            )
        clear_login_attempts(client_ip)
        token = create_session()
        response = RedirectResponse(url=f"{ADMIN_PREFIX}/", status_code=303)
        response.set_cookie(
            key="admin_token",
            value=token,
            httponly=True,
            max_age=86400,  # 24 horas
            samesite="lax",
            secure=not settings.debug  # HTTPS apenas em produção
        )
        return response

    # Registra tentativa falhada
    record_login_attempt(client_ip)
    return RedirectResponse(url=f"{ADMIN_PREFIX}/login?error=Senha incorreta", status_code=303)


@router.get("/logout")
async def admin_logout(admin_token: str | None = Cookie(None)):
    """Encerra a sessão admin e invalida o token."""
    invalidate_session(admin_token)
    response = RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)
    response.delete_cookie("admin_token")
    return response
