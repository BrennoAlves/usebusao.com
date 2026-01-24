import asyncio
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from ..config import get_settings, get_logger

settings = get_settings()
logger = get_logger()

# Global scheduler instance
_scheduler: AsyncIOScheduler | None = None


def get_scheduler() -> AsyncIOScheduler:
    """Get the global scheduler instance."""
    global _scheduler
    if _scheduler is None:
        _scheduler = AsyncIOScheduler(
            timezone="America/Sao_Paulo",
            job_defaults={
                "coalesce": True,
                "max_instances": 1,
                "misfire_grace_time": 3600,  # 1 hour
            }
        )
    return _scheduler


def is_scheduler_running() -> bool:
    """Check if the scheduler is running."""
    global _scheduler
    return _scheduler is not None and _scheduler.running


def start_scheduler():
    """Start the scheduler and add jobs."""
    scheduler = get_scheduler()

    if scheduler.running:
        logger.warning("Scheduler already running")
        return

    # Add weekly scraping job
    scheduler.add_job(
        run_scraping_job,
        CronTrigger(
            day_of_week=settings.scraping_cron_day,
            hour=settings.scraping_cron_hour,
            minute=settings.scraping_cron_minute,
        ),
        id="weekly_scraping",
        name="Weekly Bus Schedule Scraping",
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


def stop_scheduler():
    """Stop the scheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


async def run_scraping_job():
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


async def keep_alive_job():
    """Self-ping to keep the application alive."""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get("http://localhost:8000/ping")
            if response.status_code == 200:
                logger.debug("Keep-alive ping successful")
            else:
                logger.warning(f"Keep-alive ping returned {response.status_code}")
    except Exception as e:
        logger.warning(f"Keep-alive ping failed: {e}")


async def trigger_manual_scraping(empresa_id: int | None = None):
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
