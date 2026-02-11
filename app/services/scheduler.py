"""
Serviço de agendamento de scraping automático.

Gerencia o scheduler APScheduler para executar scraping diário,
com suporte a disparo manual e verificação de status.
"""
from datetime import datetime, time
from typing import Any
from typing import ClassVar

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from ..config import get_settings, get_logger

settings = get_settings()
logger = get_logger()


class SchedulerManager:
    """Singleton manager for the APScheduler instance."""

    _instance: ClassVar["SchedulerManager | None"] = None
    _scheduler: AsyncIOScheduler | None = None

    def __new__(cls) -> "SchedulerManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @property
    def scheduler(self) -> AsyncIOScheduler:
        """Get or create the scheduler instance."""
        if self._scheduler is None:
            self._scheduler = AsyncIOScheduler(
                timezone="America/Sao_Paulo",
                job_defaults={
                    "coalesce": True,
                    "max_instances": 1,
                    "misfire_grace_time": 3600,  # 1 hour
                }
            )
        return self._scheduler

    def is_running(self) -> bool:
        """Check if the scheduler is running."""
        return self._scheduler is not None and self._scheduler.running

    def start(self) -> None:
        """Start the scheduler and add jobs."""
        scheduler = self.scheduler

        if scheduler.running:
            logger.warning("Scheduler already running")
            return

        # Add daily scraping job (runs every day at configured time)
        cron_kwargs: dict[str, Any] = {
            "hour": settings.scraping_cron_hour,
            "minute": settings.scraping_cron_minute,
        }
        # Only add day_of_week if not running daily
        if settings.scraping_cron_day != "*":
            cron_kwargs["day_of_week"] = settings.scraping_cron_day

        scheduler.add_job(
            run_scraping_job,
            CronTrigger(**cron_kwargs),
            id="daily_scraping",
            name="Daily Bus Schedule Scraping",
            replace_existing=True,
        )

        # Add keep-alive job (every 10 minutes)
        scheduler.add_job(
            keep_alive_job,
            "interval",
            seconds=settings.keep_alive_interval,
            id="keep_alive",
            name="Keep-Alive Ping",
            replace_existing=True,
        )

        scheduler.start()
        logger.info("Scheduler started with weekly scraping and keep-alive jobs")

    def stop(self) -> None:
        """Stop the scheduler."""
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("Scheduler stopped")


# Module-level functions for backwards compatibility
_manager = SchedulerManager()


def get_scheduler() -> AsyncIOScheduler:
    """Get the global scheduler instance."""
    return _manager.scheduler


def is_scheduler_running() -> bool:
    """Check if the scheduler is running."""
    return _manager.is_running()


def start_scheduler() -> None:
    """Start the scheduler and add jobs."""
    _manager.start()


def stop_scheduler() -> None:
    """Stop the scheduler."""
    _manager.stop()


async def run_scraping_job() -> None:
    """Execute the scraping job for all active companies."""
    from .scraper_service import ScraperService

    logger.info("Starting scheduled scraping job")
    start_time = datetime.utcnow()

    try:
        service = ScraperService()
        results = await service.scrape_all_empresas()

        duration = (datetime.utcnow() - start_time).total_seconds()
        logger.info(
            f"Scraping job completed in {duration:.2f}s. "
            f"Success: {results['success']}, Errors: {results['errors']}"
        )

    except Exception as e:
        duration = (datetime.utcnow() - start_time).total_seconds()
        logger.error(f"Scraping job failed after {duration:.2f}s: {e}")


async def keep_alive_job() -> None:
    """Self-ping to keep the application alive."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get("http://localhost:8000/ping")
            if response.status_code == 200:
                logger.debug("Keep-alive ping successful")
            else:
                logger.warning(f"Keep-alive ping returned {response.status_code}")
    except httpx.RequestError as e:
        logger.warning(f"Keep-alive ping failed: {e}")


async def trigger_manual_scraping(empresa_id: int | None = None) -> dict:
    """
    Manually trigger scraping.

    Args:
        empresa_id: If provided, only scrape this company. Otherwise scrape all.
    """
    from .scraper_service import ScraperService

    logger.info(f"Manual scraping triggered for empresa_id={empresa_id}")

    service = ScraperService()

    if empresa_id:
        result = await service.scrape_empresa(empresa_id)
    else:
        result = await service.scrape_all_empresas()

    return result
