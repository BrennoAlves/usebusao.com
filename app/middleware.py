"""Middlewares da aplicação usebusao.com."""

import asyncio
import time

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from .config import Settings


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limiting in-memory por IP."""

    def __init__(self, app, requests_limit: int = 100, window_seconds: int = 60):
        super().__init__(app)
        self.requests_limit = requests_limit
        self.window_seconds = window_seconds
        self.requests: dict[str, list[float]] = {}
        self._last_cleanup = time.time()
        self._cleanup_interval = 300

    def _cleanup_old_entries(self, current_time: float) -> None:
        if current_time - self._last_cleanup < self._cleanup_interval:
            return
        stale_ips = []
        for ip, timestamps in self.requests.items():
            self.requests[ip] = [t for t in timestamps if current_time - t < self.window_seconds]
            if not self.requests[ip]:
                stale_ips.append(ip)
        for ip in stale_ips:
            del self.requests[ip]
        self._last_cleanup = current_time

    async def dispatch(self, request: Request, call_next):
        client_ip = (request.client.host if request.client else None) or "unknown"
        current_time = time.time()

        self._cleanup_old_entries(current_time)

        if client_ip in self.requests:
            self.requests[client_ip] = [
                t for t in self.requests[client_ip] if current_time - t < self.window_seconds
            ]

        if client_ip in self.requests and len(self.requests[client_ip]) >= self.requests_limit:
            return Response(
                content='{"detail": "Rate limit exceeded"}',
                status_code=429,
                media_type="application/json",
            )

        self.requests.setdefault(client_ip, []).append(current_time)
        return await call_next(request)


_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net "
    "https://pagead2.googlesyndication.com https://partner.googleadservices.com "
    "https://www.googletagservices.com https://tpc.googlesyndication.com "
    "https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google "
    "https://challenges.cloudflare.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "frame-src 'self' https://googleads.g.doubleclick.net https://tpc.googlesyndication.com "
    "https://www.google.com https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google "
    "https://challenges.cloudflare.com; "
    "img-src 'self' data: https://pagead2.googlesyndication.com "
    "https://googleads.g.doubleclick.net https://www.google.com "
    "https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google; "
    "connect-src 'self' https://pagead2.googlesyndication.com "
    "https://googleads.g.doubleclick.net https://ep1.adtrafficquality.google "
    "https://ep2.adtrafficquality.google https://csi.gstatic.com; "
    # Diretivas de endurecimento sem quebrar scripts inline nem o AdSense:
    # 'unsafe-inline' em script-src/style-src é mantido de propósito — o Google
    # AdSense injeta scripts inline próprios sem nonce e quebraria com CSP estrito.
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self';"
)


def setup_middlewares(app: FastAPI, settings: Settings) -> None:
    """Registra todos os middlewares na ordem correta."""
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.middleware("http")
    async def add_cache_control_header(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static"):
            response.headers["Cache-Control"] = "public, max-age=604800, immutable"
        elif request.url.path.startswith("/adoado"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        elif request.method in ("GET", "HEAD") and (
            request.url.path == "/"
            or request.url.path.startswith("/rota")
            or request.url.path.startswith("/empresa")
            or request.url.path.startswith("/api")
        ):
            response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=60"
        return response

    @app.middleware("http")
    async def purge_cloudflare_apos_mutacao_admin(request: Request, call_next):
        """Limpa o cache do edge quando o admin altera conteúdo público.

        Restrito a mutações autenticadas (fora do login) para que tentativas
        de login não possam ser usadas para esvaziar o cache repetidamente.
        """
        response = await call_next(request)
        if (
            request.method not in ("GET", "HEAD", "OPTIONS")
            and request.url.path.startswith("/adoado")
            and "/login" not in request.url.path
            and response.status_code < 400
        ):
            from .utils.cloudflare import purgar_cache_cloudflare

            asyncio.get_running_loop().create_task(purgar_cache_cloudflare())
        return response

    @app.middleware("http")
    async def remember_me_session_restore(request: Request, call_next):
        """Seta cookie admin_token quando sessão é restaurada via remember-me."""
        response = await call_next(request)
        new_token = getattr(request.state, "new_admin_token", None)
        if new_token:
            response.set_cookie(
                key="admin_token",
                value=new_token,
                httponly=True,
                max_age=86400,
                samesite="lax",
                secure=not settings.debug,
            )
        return response

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault("Content-Security-Policy", _CSP)
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        if proto == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    @app.middleware("http")
    async def redirect_trailing_slash(request: Request, call_next):
        """Redireciona /path/ para /path para evitar URLs duplicadas (SEO)."""
        path = request.url.path
        # /adoado/ é registrado pelo FastAPI com trailing slash — não redirecionar
        if path == "/adoado/":
            return await call_next(request)
        if path != "/" and path.endswith("/"):
            target = str(request.url).replace(path, path.rstrip("/"), 1)
            from fastapi.responses import RedirectResponse

            return RedirectResponse(url=target, status_code=301)
        return await call_next(request)

    @app.middleware("http")
    async def redirect_www_to_apex(request: Request, call_next):
        """Canonical redirect de www.usebusao.com para usebusao.com."""
        host = (request.url.hostname or "").lower()
        if host == "www.usebusao.com":
            from fastapi.responses import RedirectResponse

            target = request.url.replace(netloc="usebusao.com")
            return RedirectResponse(url=str(target), status_code=301)
        return await call_next(request)

    app.add_middleware(
        RateLimitMiddleware,
        requests_limit=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window,
    )
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxy_ips)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "Authorization"],
    )
    # Valida o header Host contra a lista de domínios esperados (anti host-confusion).
    # Inclui localhost/testserver para health checks internos e suíte de testes.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
