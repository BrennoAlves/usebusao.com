"""
Endpoints de health check e ping.

Verifica o estado do banco de dados e do scheduler,
retornando status detalhado para monitoramento.
"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database import get_db

router = APIRouter()
settings = get_settings()


@router.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    """Health check endpoint with detailed status."""
    status: dict[str, Any] = {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "version": settings.app_version,
        "checks": {},
    }

    # Database check
    try:
        await db.execute(text("SELECT 1"))
        status["checks"]["database"] = {"status": "healthy"}
    except SQLAlchemyError as e:
        status["status"] = "unhealthy"
        status["checks"]["database"] = {"status": "unhealthy", "error": str(e)}

    # Scheduler check
    from ..services.scheduler import is_scheduler_running

    scheduler_running = is_scheduler_running()
    status["checks"]["scheduler"] = {
        "status": "healthy" if scheduler_running else "disabled",
        "enabled": settings.scheduler_enabled,
    }

    return status


@router.get("/ping")
async def ping():
    """Simple ping endpoint for keep-alive."""
    return {"pong": True, "timestamp": datetime.utcnow().isoformat()}
