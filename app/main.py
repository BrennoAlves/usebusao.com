"""
Ponto de entrada principal da aplicação UseBusao.

Configura o FastAPI, middlewares (CORS, rate limiting, GZip, cache),
monta arquivos estáticos, registra rotas da API e páginas, define
endpoints SEO (robots.txt, sitemap.xml, ads.txt) e handlers de erro.
"""
from contextlib import asynccontextmanager
from pathlib import Path
import time
from datetime import datetime

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse

from .config import get_settings, setup_logging, get_logger
from .database import init_db, close_db
from .routers import empresas_router, rotas_router, health_router, pages_router, admin_router
from .services.scheduler import start_scheduler, stop_scheduler

settings = get_settings()
logger = setup_logging(settings.debug)

# Cache busting version (muda a cada restart/deploy)
CACHE_VERSION = str(int(time.time()))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup
    logger = get_logger()
    logger.info("Starting UseBusao application...")

    # Bloqueio de segurança: admin key padrão em produção
    if settings.admin_api_key == "change-me-in-production":
        if not settings.debug:
            logger.critical(
                "SEGURANÇA: admin_api_key está com valor padrão em produção! "
                "O painel admin será bloqueado até que ADMIN_API_KEY seja definido no .env."
            )
        else:
            logger.warning(
                "AVISO: Usando admin_api_key padrão. "
                "Defina ADMIN_API_KEY no .env antes de ir para produção."
            )

    await init_db()
    logger.info("Database initialized")

    if settings.scheduler_enabled:
        start_scheduler()
        logger.info("Scheduler started")

    yield

    # Shutdown
    logger.info("Shutting down UseBusao application...")
    stop_scheduler()
    await close_db()
    logger.info("Application shutdown complete")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Sistema de horarios de onibus com scraping automático",
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Trust Proxy Headers (para Nginx/Load Balancers)
# Apenas aceita headers X-Forwarded-For de IPs confiáveis (configurável via TRUSTED_PROXY_IPS)
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxy_ips)


# Rate limiting middleware (simple implementation)
class RateLimitMiddleware:
    """Simple in-memory rate limiting."""

    def __init__(self, app, requests_limit: int = 100, window_seconds: int = 60):
        self.app = app
        self.requests_limit = requests_limit
        self.window_seconds = window_seconds
        self.requests: dict[str, list[float]] = {}
        self._last_cleanup = time.time()
        self._cleanup_interval = 300  # Cleanup every 5 minutes

    def _cleanup_old_entries(self, current_time: float):
        """Remove stale entries from all IPs to prevent memory growth."""
        if current_time - self._last_cleanup < self._cleanup_interval:
            return

        # Remove entries older than window_seconds for all IPs
        stale_ips = []
        for ip, timestamps in self.requests.items():
            self.requests[ip] = [
                t for t in timestamps
                if current_time - t < self.window_seconds
            ]
            if not self.requests[ip]:
                stale_ips.append(ip)

        # Remove empty IP entries
        for ip in stale_ips:
            del self.requests[ip]

        self._last_cleanup = current_time

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            client_ip = scope.get("client", ("unknown", 0))[0]
            current_time = time.time()

            # Periodic cleanup of all stale entries
            self._cleanup_old_entries(current_time)

            # Clean old entries for this IP
            if client_ip in self.requests:
                self.requests[client_ip] = [
                    t for t in self.requests[client_ip]
                    if current_time - t < self.window_seconds
                ]

            # Check rate limit
            if client_ip in self.requests and len(self.requests[client_ip]) >= self.requests_limit:
                response = Response(
                    content='{"detail": "Rate limit exceeded"}',
                    status_code=429,
                    media_type="application/json"
                )
                await response(scope, receive, send)
                return

            # Record request
            if client_ip not in self.requests:
                self.requests[client_ip] = []
            self.requests[client_ip].append(current_time)

        await self.app(scope, receive, send)


# Wrap app with rate limiting middleware
app_with_rate_limit = RateLimitMiddleware(
    app,
    requests_limit=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window
)
# Reassign to app variable for rest of middleware chain
app = app_with_rate_limit  # type: ignore[assignment]

# Recreate FastAPI app reference for route registration
_app = app.app if hasattr(app, 'app') else app

# Mount static files (static/ and templates/ are inside app/)
app_path = Path(__file__).parent
_app.mount("/static", StaticFiles(directory=app_path / "static"), name="static")

# Redirect host www -> apex to consolidate SEO signals
@_app.middleware("http")
async def redirect_www_to_apex(request: Request, call_next):
    """Canonical redirect from www.usebusao.com to usebusao.com."""
    host = (request.url.hostname or "").lower()
    if host == "www.usebusao.com":
        target = request.url.replace(netloc="usebusao.com")
        return RedirectResponse(url=str(target), status_code=301)
    return await call_next(request)

# Redirect trailing slash to non-trailing (SEO canonical)
@_app.middleware("http")
async def redirect_trailing_slash(request: Request, call_next):
    """Redirect /path/ to /path to avoid duplicate URLs."""
    path = request.url.path
    # O dashboard admin é registrado como /adoado/ e o FastAPI já redireciona
    # /adoado -> /adoado/. Se canonizarmos /adoado/ -> /adoado, entra em loop.
    if path == "/adoado/":
        return await call_next(request)
    if path != "/" and path.endswith("/"):
        target = str(request.url).replace(path, path.rstrip("/"), 1)
        return RedirectResponse(url=target, status_code=301)
    return await call_next(request)

# Middleware for Cache-Control
@_app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Set conservative security headers on all responses."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()"
    )
    
    csp = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://pagead2.googlesyndication.com https://partner.googleadservices.com https://www.googletagservices.com https://tpc.googlesyndication.com https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "frame-src 'self' https://googleads.g.doubleclick.net https://tpc.googlesyndication.com https://www.google.com https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google; "
        "img-src 'self' data: https://pagead2.googlesyndication.com https://googleads.g.doubleclick.net https://www.google.com https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google; "
        "connect-src 'self' https://pagead2.googlesyndication.com https://googleads.g.doubleclick.net https://ep1.adtrafficquality.google https://ep2.adtrafficquality.google https://csi.gstatic.com;"
    )
    response.headers.setdefault("Content-Security-Policy", csp)

    # HSTS only when request is served over HTTPS.
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    if proto == "https":
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains"
        )
    return response


@_app.middleware("http")
async def remember_me_session_restore(request: Request, call_next):
    """Seta cookie admin_token quando sessão é restaurada via remember-me."""
    response = await call_next(request)
    new_token = getattr(request.state, "new_admin_token", None)
    if new_token:
        from .config import get_settings as _get_settings
        _settings = _get_settings()
        response.set_cookie(
            key="admin_token",
            value=new_token,
            httponly=True,
            max_age=86400,
            samesite="lax",
            secure=not _settings.debug,
        )
    return response


@_app.middleware("http")
async def add_cache_control_header(request: Request, call_next):
    """Add Cache-Control headers to responses."""
    response = await call_next(request)
    
    # Static files: Cache for 7 days (as they have version hashes or change rarely)
    if request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "public, max-age=604800, immutable"
    # Admin pages and APIs: never cache (avoid stale state in panel navigation)
    elif request.url.path.startswith("/adoado"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    # Dynamic content (Public Pages): Cache for 5 minutes (300s)
    # Good balance: reduces DB load vs data freshness
    elif request.method == "GET" and (
        request.url.path == "/" or 
        request.url.path.startswith("/rota") or 
        request.url.path.startswith("/empresa") or
        request.url.path.startswith("/api")
    ):
        # Enable caching for public routes (5 minutes)
        response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=60"
        # response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        # response.headers["Pragma"] = "no-cache"
        # del response.headers["Expires"]
        
    return response

# GZip Compression
from fastapi.middleware.gzip import GZipMiddleware
_app.add_middleware(GZipMiddleware, minimum_size=1000)

# SEO Endpoints
from .database import get_db
from sqlalchemy import select
from .models import Rota, Empresa

@_app.get("/robots.txt", response_class=Response)
async def robots_txt():
    """Return robots.txt file."""
    content = """User-agent: *
Allow: /
Disallow: /adoado/
Disallow: /adote/enviar
Disallow: /api/
Disallow: /busca
Sitemap: https://usebusao.com/sitemap.xml
"""
    return Response(content=content, media_type="text/plain")


@_app.get("/ads.txt", response_class=Response)
async def ads_txt():
    """Return ads.txt file."""
    content = "google.com, pub-8618336741097903, DIRECT, f08c47fec0942fa0"
    return Response(content=content, media_type="text/plain")

@_app.get("/sw.js", include_in_schema=False)
async def service_worker():
    """Serve service worker from root."""
    return FileResponse(app_path / "static/sw.js", media_type="application/javascript")


@_app.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    """Serve favicon path expected by crawlers and browsers."""
    return FileResponse(app_path / "static/img/icon-192.png", media_type="image/png")


@_app.get("/sitemap.xml", response_class=Response)
async def sitemap_xml():
    """Generate dynamic sitemap."""
    base_url = "https://usebusao.com"
    
    # XML Header
    xml = ['<?xml version="1.0" encoding="UTF-8"?>']
    xml.append('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">')
    
    # Static Routes
    today = datetime.now().strftime("%Y-%m-%d")
    static_routes = [
        ("/", "daily", "1.0"),
        ("/rotas", "weekly", "0.8"),
        ("/adote", "daily", "0.7"),
        ("/sobre", "monthly", "0.6"),
        ("/privacidade", "monthly", "0.5"),
        ("/contato", "monthly", "0.5"),
    ]

    for path, freq, prio in static_routes:
        xml.append(f"""
    <url>
        <loc>{base_url}{path}</loc>
        <lastmod>{today}</lastmod>
        <changefreq>{freq}</changefreq>
        <priority>{prio}</priority>
    </url>""")

    # Dynamic Routes (Rotas)
    async for db in get_db():
        # Get active routes
        result = await db.execute(select(Rota).where(Rota.ativa == True))
        rotas = result.scalars().all()
        
        for rota in rotas:
            updated = rota.updated_at.strftime("%Y-%m-%d") if rota.updated_at else datetime.now().strftime("%Y-%m-%d")
            xml.append(f"""
    <url>
        <loc>{base_url}/rota/{rota.slug}</loc>
        <lastmod>{updated}</lastmod>
        <changefreq>weekly</changefreq>
        <priority>0.9</priority>
    </url>""")
            
        # Get active companies
        result_empresas = await db.execute(select(Empresa).where(Empresa.ativa == True))
        empresas = result_empresas.scalars().all()
        
        for empresa in empresas:
             updated = empresa.ultima_atualizacao.strftime("%Y-%m-%d") if empresa.ultima_atualizacao else datetime.now().strftime("%Y-%m-%d")
             xml.append(f"""
    <url>
        <loc>{base_url}/empresa/{empresa.slug}</loc>
        <lastmod>{updated}</lastmod>
        <changefreq>weekly</changefreq>
        <priority>0.8</priority>
    </url>""")
        break # Only one session needed

    xml.append('</urlset>')
    
    return Response(content="".join(xml), media_type="application/xml")


# Include API routers
_app.include_router(health_router, tags=["Health"])
_app.include_router(empresas_router, prefix="/api", tags=["Empresas"])
_app.include_router(rotas_router, prefix="/api", tags=["Rotas"])
# Admin route uses obscure prefix to prevent discovery
_app.include_router(admin_router, prefix="/adoado", tags=["Admin"])
_app.include_router(pages_router, tags=["Pages"])


# Error handlers
@_app.exception_handler(401)
async def unauthorized_handler(request: Request, exc):
    """Redireciona para login quando sessão admin expira (páginas).
    API endpoints recebem 401 JSON normalmente."""
    if request.url.path.startswith("/adoado/api/"):
        return Response(
            content='{"detail": "Not authenticated"}',
            status_code=401,
            media_type="application/json"
        )
    if request.url.path.startswith("/adoado"):
        return RedirectResponse(url="/adoado/login", status_code=303)
    return Response(content='{"detail": "Not authenticated"}', status_code=401, media_type="application/json")


@_app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    """Handle 404 errors."""
    if request.url.path.startswith("/api"):
        return Response(
            content='{"detail": "Not found"}',
            status_code=404,
            media_type="application/json"
        )

    templates = Jinja2Templates(directory=app_path / "templates")
    return templates.TemplateResponse(
        request,
        "errors/404.html",
        {"request": request, "cache_v": CACHE_VERSION},
        status_code=404
    )


@_app.exception_handler(500)
async def server_error_handler(request: Request, exc):
    """Handle 500 errors."""
    logger = get_logger()
    logger.error(f"Internal server error: {exc}")

    if request.url.path.startswith("/api"):
        return Response(
            content='{"detail": "Internal server error"}',
            status_code=500,
            media_type="application/json"
        )

    templates = Jinja2Templates(directory=app_path / "templates")
    return templates.TemplateResponse(
        request,
        "errors/500.html",
        {"request": request, "cache_v": CACHE_VERSION},
        status_code=500
    )
