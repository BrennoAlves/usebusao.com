from .admin import router as admin_router
from .empresas import router as empresas_router
from .health import router as health_router
from .pages import router as pages_router
from .rotas import router as rotas_router
from .tracking import router as tracking_router

__all__ = [
    "empresas_router",
    "rotas_router",
    "health_router",
    "pages_router",
    "admin_router",
    "tracking_router",
]
