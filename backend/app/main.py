import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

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
    docs_url="/docs",
    redoc_url="/redoc",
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

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            import time

            client_ip = scope.get("client", ("unknown", 0))[0]
            current_time = time.time()

            # Clean old entries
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

# Mount static files
frontend_path = Path(__file__).parent.parent.parent / "frontend"
if frontend_path.exists():
    _app.mount("/static", StaticFiles(directory=frontend_path / "static"), name="static")

# Include API routers
_app.include_router(health_router, tags=["Health"])
_app.include_router(empresas_router, prefix="/api", tags=["Empresas"])
_app.include_router(rotas_router, prefix="/api", tags=["Rotas"])
_app.include_router(admin_router, prefix="/admin", tags=["Admin"])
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

    templates = Jinja2Templates(directory=frontend_path / "templates")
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

    templates = Jinja2Templates(directory=frontend_path / "templates")
    return templates.TemplateResponse(
        "errors/500.html",
        {"request": request},
        status_code=500
    )
