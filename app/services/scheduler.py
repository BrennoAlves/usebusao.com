"""
Serviço de agendamento de scraping automático.

Gerencia o scheduler APScheduler para executar scraping diário,
com suporte a disparo manual e verificação de status.
"""

from datetime import date
from typing import Any, ClassVar

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.utils.timeutils import utcnow

from ..config import get_logger, get_settings
from ..custom_types import ScrapingDetail, ScrapingResults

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
                },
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


async def executar_scraping(empresa_id: int | None = None) -> ScrapingResults:
    """Adapter: abre a sessão, monta os colaboradores reais e roda o scraping.

    Sem `empresa_id`, roda todas as empresas ativas; com ID, roda só aquela
    (inclusive inativa — é o gatilho manual do admin).

    Imports locais de propósito: `app.scrapers` carrega o Playwright, que não
    precisa ocupar memória do processo web enquanto não há scraping rodando.
    """
    from sqlalchemy import select

    from ..database import AsyncSessionLocal
    from ..models import Empresa
    from ..scrapers import get_scraper_for_empresa
    from .gemini_service import GeminiService
    from .scraper_service import scrape_empresas

    if empresa_id is None:
        query = select(Empresa).where(Empresa.ativa.is_(True))
    else:
        query = select(Empresa).where(Empresa.id == empresa_id)

    async with AsyncSessionLocal() as db:
        empresas = (await db.execute(query)).scalars().all()
        return await scrape_empresas(
            db,
            empresas,
            obter_scraper=lambda empresa: get_scraper_for_empresa(
                empresa_slug=empresa.slug,
                empresa_id=empresa.id,
                base_url=empresa.site_url or "",
            ),
            processar_observacoes=GeminiService().processar_observacoes,
            hoje=date.today(),
        )


async def run_scraping_job() -> None:
    """Executa o job de scraping para todas as empresas ativas."""
    logger.info("Starting scheduled scraping job")
    start_time = utcnow()

    try:
        results = await executar_scraping()

        duration = (utcnow() - start_time).total_seconds()
        logger.info(
            f"Scraping job completed in {duration:.2f}s. "
            f"Success: {results['success']}, Errors: {results['errors']}"
        )

        from ..utils.cloudflare import purgar_cache_cloudflare

        await purgar_cache_cloudflare()

    except Exception as e:
        duration = (utcnow() - start_time).total_seconds()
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


async def trigger_manual_scraping(
    empresa_id: int | None = None,
) -> ScrapingResults | ScrapingDetail:
    """Dispara scraping manual — uma empresa pelo ID ou todas se empresa_id for None."""
    logger.info(f"Manual scraping triggered for empresa_id={empresa_id}")

    resultados = await executar_scraping(empresa_id)

    if not empresa_id:
        return resultados

    # No modo individual o painel admin espera o detalhe da empresa, não o agregado.
    if not resultados["details"]:
        return {
            "empresa_id": empresa_id,
            "empresa_slug": "",
            "success": False,
            "error": "Empresa not found",
        }
    return resultados["details"][0]
