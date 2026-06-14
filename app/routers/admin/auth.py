"""
Rotas de autenticação do painel administrativo.

Gerencia login, logout e redirecionamento de sessões
para o painel admin do UseBusao.
"""

import hmac

from fastapi import APIRouter, Cookie, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ...config import get_logger
from .dependencias import (
    ADMIN_PREFIX,
    REMEMBER_MAX_AGE_SECONDS,
    check_login_rate_limit,
    clear_login_attempts,
    create_remember_token,
    create_session,
    invalidate_session,
    record_login_attempt,
    settings,
    templates,
)

router = APIRouter()
logger = get_logger()


@router.get("/login", response_class=HTMLResponse)
async def admin_login_page(request: Request, error: str = ""):
    """Página de login do admin."""
    return templates.TemplateResponse(
        request,
        "admin/login.html",
        {
            "request": request,
            "error": error,
            "page_title": "Login - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        },
    )


@router.post("/login")
async def admin_login(
    request: Request,
    passkey: str = Form(...),
    remember_me: str | None = Form(None),
):
    """Processa login do admin com rate limiting e remember-me opcional."""
    client_ip = request.client.host if request.client else "unknown"

    # Verifica rate limit
    if not check_login_rate_limit(client_ip):
        logger.warning(
            "Login admin bloqueado por rate limit", extra={"extra_data": {"ip": client_ip}}
        )
        return RedirectResponse(
            url=f"{ADMIN_PREFIX}/login?error=Muitas tentativas. Aguarde 15 minutos.",
            status_code=303,
        )

    if hmac.compare_digest(passkey, settings.admin_api_key):
        # Bloqueia login se admin key é o valor padrão em produção
        if settings.admin_api_key == "change-me-in-production" and not settings.debug:
            return RedirectResponse(
                url=f"{ADMIN_PREFIX}/login?error=Admin não configurado. Defina ADMIN_API_KEY no .env.",
                status_code=303,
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
            secure=not settings.debug,
        )

        # Remember-me: cookie assinado de longa duração (30 dias)
        if remember_me == "true":
            remember_token = create_remember_token()
            response.set_cookie(
                key="admin_remember",
                value=remember_token,
                httponly=True,
                max_age=REMEMBER_MAX_AGE_SECONDS,
                samesite="lax",
                secure=not settings.debug,
            )

        return response

    # Registra tentativa falhada
    record_login_attempt(client_ip)
    logger.warning("Tentativa de login admin falhou", extra={"extra_data": {"ip": client_ip}})
    return RedirectResponse(url=f"{ADMIN_PREFIX}/login?error=Senha incorreta", status_code=303)


@router.get("/logout")
async def admin_logout(admin_token: str | None = Cookie(None)):
    """Encerra a sessão admin e invalida ambos os tokens."""
    invalidate_session(admin_token)
    response = RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)
    response.delete_cookie("admin_token")
    response.delete_cookie("admin_remember")
    return response
