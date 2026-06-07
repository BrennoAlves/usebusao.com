"""Ponto de entrada da aplicação UseBusao."""

import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .config import get_logger, get_settings, setup_logging
from .database import close_db, init_db
from .errors import register_error_handlers
from .middleware import setup_middlewares
from .routers import (
    admin_router,
    empresas_router,
    health_router,
    pages_router,
    rotas_router,
    tracking_router,
)
from .routers.seo import router as seo_router
from .services.scheduler import start_scheduler, stop_scheduler

settings = get_settings()
setup_logging(settings.debug)
CACHE_VERSION = str(int(time.time()))
APP_PATH = Path(__file__).parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger = get_logger()
    logger.info("Starting UseBusao application...")

    if settings.admin_api_key == "change-me-in-production":
        if not settings.debug:
            logger.critical(
                "SEGURANÇA: admin_api_key está com valor padrão em produção! "
                "O painel admin será bloqueado até que ADMIN_API_KEY seja definido no .env."
            )
        else:
            logger.warning("AVISO: Usando admin_api_key padrão. Defina ADMIN_API_KEY no .env.")

    await init_db()
    logger.info("Database initialized")

    if settings.scheduler_enabled:
        start_scheduler()
        logger.info("Scheduler started with weekly scraping and keep-alive jobs")

    yield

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

setup_middlewares(app, settings)

app.mount("/static", StaticFiles(directory=APP_PATH / "static"), name="static")

app.include_router(health_router, tags=["Health"])
app.include_router(seo_router)
app.include_router(empresas_router, prefix="/api", tags=["Empresas"])
app.include_router(rotas_router, prefix="/api", tags=["Rotas"])
app.include_router(tracking_router, prefix="/api", tags=["Tracking"])
app.include_router(admin_router, prefix="/adoado", tags=["Admin"])
app.include_router(pages_router, tags=["Pages"])

register_error_handlers(app, APP_PATH, CACHE_VERSION)
