from contextlib import asynccontextmanager
from pathlib import Path
import time

from fastapi import FastAPI, Request, Response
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup
    logger = get_logger()
    logger.info("Starting HorarioBus application...")

    # Security warning for default password
    if settings.admin_api_key == "change-me-in-production":
        logger.warning(
            "SECURITY WARNING: Using default admin_api_key. "
            "Set ADMIN_API_KEY environment variable in production!"
        )

    await init_db()
    logger.info("Database initialized")

    if settings.scheduler_enabled:
        start_scheduler()
        logger.info("Scheduler started")

    yield

    # Shutdown
    logger.info("Shutting down HorarioBus application...")
    stop_scheduler()
    await close_db()
    logger.info("Application shutdown complete")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Sistema de horários de ônibus com scraping automático",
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


app = RateLimitMiddleware(
    app,
    requests_limit=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window
)

# Recreate FastAPI app reference for route registration
_app = app.app if hasattr(app, 'app') else app

# Mount static files (static/ and templates/ are inside app/)
app_path = Path(__file__).parent
_app.mount("/static", StaticFiles(directory=app_path / "static"), name="static")

# Include API routers
_app.include_router(health_router, tags=["Health"])
_app.include_router(empresas_router, prefix="/api", tags=["Empresas"])
_app.include_router(rotas_router, prefix="/api", tags=["Rotas"])
# Admin route uses obscure prefix to prevent discovery
_app.include_router(admin_router, prefix="/adoado", tags=["Admin"])
_app.include_router(pages_router, tags=["Pages"])


# Error handlers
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
        "errors/404.html",
        {"request": request},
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
        "errors/500.html",
        {"request": request},
        status_code=500
    )
