"""
Serviço orquestrador de scraping.

Gerencia a execução de scrapers para cada empresa de ônibus,
com validação de dados, retries e registro de logs de execução.
"""

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.timeutils import utcnow

from ..config import get_logger
from ..custom_types import RotaScrapedData, ScrapingDetail, ScrapingResults
from ..database import AsyncSessionLocal
from ..models import Empresa, Horario, LogExecucao, ProblemaRota, Rota
from ..scrapers import get_scraper_for_empresa
from ..scrapers.base import BaseScraper, ScraperError
from ..scrapers.constants import SKIP_ROUTES
from ..scrapers.playwright_base import PlaywrightScraperError
from .diff import DiffService
from .gemini_service import GeminiService
from .slug_service import resolve_unique_route_slug

logger = get_logger()

_RAW_OBS_INDICATORS = [
    "TELS.:",
    "SITE:",
    "WWW.",
    "E-MAIL:",
    "CLIQUE",
    "Última versão",
    " | ",
    "<br",
]


def _looks_raw(text: str) -> bool:
    """Check if observation text looks like unprocessed raw PDF text."""
    return any(ind in text for ind in _RAW_OBS_INDICATORS)


class ScraperService:
    """Service for managing and executing scrapers."""

    async def scrape_all_empresas(self) -> ScrapingResults:
        """Scrape all active companies."""
        results: ScrapingResults = {
            "success": 0,
            "errors": 0,
            "details": [],
        }

        async with AsyncSessionLocal() as db:
            # Get all active companies
            query = select(Empresa).where(Empresa.ativa == True)
            result = await db.execute(query)
            empresas = result.scalars().all()

            for empresa in empresas:
                try:
                    empresa_result = await self._scrape_empresa(db, empresa)
                    if empresa_result["success"]:
                        results["success"] += 1
                    else:
                        results["errors"] += 1
                    results["details"].append(empresa_result)

                except Exception as e:
                    logger.error(f"Error scraping {empresa.slug}: {e}")
                    results["errors"] += 1
                    results["details"].append(
                        {
                            "empresa_id": empresa.id,
                            "empresa_slug": empresa.slug,
                            "success": False,
                            "error": str(e),
                        }
                    )

        return results

    async def scrape_empresa(self, empresa_id: int) -> ScrapingDetail:
        """Scrape a single company by ID."""
        async with AsyncSessionLocal() as db:
            query = select(Empresa).where(Empresa.id == empresa_id)
            result = await db.execute(query)
            empresa = result.scalar_one_or_none()

            if not empresa:
                return {
                    "success": False,
                    "error": "Empresa not found",
                    "empresa_id": empresa_id,
                    "empresa_slug": "",  # Slug is unknown -> empty string check
                }

            return await self._scrape_empresa(db, empresa)

    async def _scrape_empresa(self, db: AsyncSession, empresa: Empresa) -> ScrapingDetail:
        """Internal method to scrape a company."""
        start_time = utcnow()
        result: ScrapingDetail = {
            "empresa_id": empresa.id,
            "empresa_slug": empresa.slug,
            "success": False,
            "rotas_updated": 0,
            "horarios_updated": 0,
        }

        try:
            # Get the scraper for this company
            scraper = await self._get_scraper(empresa)

            if not scraper:
                result["error"] = "No scraper configured for this company"
                await self._log_execution(db, empresa.id, "error", result["error"], start_time)
                return result

            async with scraper:
                scrape_result = await scraper.scrape_all()

            # Process results
            diff_service = DiffService(db)
            gemini_service = GeminiService()
            hashes = scrape_result.get("hashes", {})

            for rota_data in scrape_result["rotas"]:
                # Pular rotas com override manual temporário
                skip_until = SKIP_ROUTES.get(str(rota_data.get("numero", "")))
                if skip_until and date.today() <= skip_until:
                    logger.info(
                        f"Rota {rota_data['numero']} ignorada (override manual até {skip_until})"
                    )
                    continue

                if not scraper.validate_rota(rota_data):
                    continue

                # Find or create route
                rota = await self._find_or_create_rota(
                    db,
                    empresa.id,
                    rota_data,
                    empresa_slug=empresa.slug,
                )

                # Check content hash - skip if unchanged
                new_hash = hashes.get(rota_data["numero"])
                if new_hash and rota.content_hash == new_hash:
                    # Even if content unchanged, re-process raw observations via Gemini
                    if rota.observacoes and _looks_raw(rota.observacoes):
                        try:
                            processed = await gemini_service.processar_observacoes(rota.observacoes)
                            if processed and processed != rota.observacoes:
                                rota.observacoes = processed
                                logger.info(
                                    f"Route {rota_data['numero']} obs re-processed via Gemini"
                                )
                        except Exception:
                            pass
                    else:
                        logger.info(f"Route {rota_data['numero']} unchanged (hash match), skipping")
                    continue

                # Process raw observations through Gemini for cleaning
                raw_obs = rota_data.get("observacoes")
                if raw_obs:
                    try:
                        processed_obs = await gemini_service.processar_observacoes(raw_obs)
                        if processed_obs:
                            rota.observacoes = processed_obs
                    except Exception as e:
                        logger.warning(
                            f"Gemini processing failed for route {rota_data['numero']}, "
                            f"keeping raw text: {e}"
                        )

                result["rotas_updated"] += 1

                # Skip schedule update if manually locked
                if rota.horarios_fixos:
                    logger.info(
                        f"Route {rota_data['numero']} has horarios_fixos=True, skipping schedule update"
                    )
                    if new_hash:
                        rota.content_hash = new_hash
                    continue

                # Update schedules if available
                horarios = scrape_result["horarios"].get(rota_data["numero"], [])
                if horarios:
                    valid_horarios = [h for h in horarios if scraper.validate_horario(h)]
                    # Update route active status based on schedules
                    if valid_horarios:
                        if not rota.ativa:
                            rota.ativa = True
                            result["rotas_updated"] += 1

                        # Protection: check if new data is suspiciously small
                        existing_count_result = await db.execute(
                            select(func.count()).where(Horario.rota_id == rota.id)
                        )
                        existing_count = existing_count_result.scalar() or 0
                        new_count = len(valid_horarios)

                        if existing_count > 0 and new_count < existing_count * 0.5:
                            logger.warning(
                                f"Route {rota_data['numero']}: scraper returned {new_count} schedules "
                                f"but DB has {existing_count} — skipping update (possible partial scrape)"
                            )
                            continue

                        stats = await diff_service.compare_and_update_horarios(
                            rota.id, valid_horarios
                        )
                        result["horarios_updated"] += (
                            stats["adicoes"] + stats["remocoes"] + stats["alteracoes"]
                        )
                    else:
                        if rota.ativa:
                            rota.ativa = False
                            result["rotas_updated"] += 1
                            db.add(
                                ProblemaRota(
                                    rota_id=rota.id,
                                    texto="[AUTOMÁTICO] Rota desativada: 0 horários válidos após scraping. Horários preservados — verifique o PDF.",
                                    ip_origem="sistema",
                                )
                            )
                else:
                    # No schedules found — only deactivate, don't delete existing data
                    if rota.ativa:
                        logger.warning(
                            f"Route {rota_data['numero']}: no schedules returned, deactivating but preserving existing data"
                        )
                        rota.ativa = False
                        result["rotas_updated"] += 1
                        db.add(
                            ProblemaRota(
                                rota_id=rota.id,
                                texto="[AUTOMÁTICO] Rota desativada: scraper não retornou horários. Horários preservados — verifique o PDF.",
                                ip_origem="sistema",
                            )
                        )

                # Update content hash
                if new_hash:
                    rota.content_hash = new_hash

            # Clean up any remaining raw observations for routes not in this scrape
            all_rotas_result = await db.execute(select(Rota).where(Rota.empresa_id == empresa.id))
            for rota in all_rotas_result.scalars():
                if rota.observacoes and _looks_raw(rota.observacoes):
                    try:
                        processed = await gemini_service.processar_observacoes(rota.observacoes)
                        if processed and processed != rota.observacoes:
                            rota.observacoes = processed
                            logger.info(f"Route {rota.numero} stale obs cleaned via Gemini")
                    except Exception:
                        pass

            # Update empresa timestamp
            empresa.ultima_atualizacao = utcnow()
            await db.commit()

            result["success"] = True
            await self._log_execution(
                db,
                empresa.id,
                "success",
                f"Updated {result['rotas_updated']} routes, {result['horarios_updated']} schedule changes",
                start_time,
                result["rotas_updated"],
                result["horarios_updated"],
            )

        except (ScraperError, PlaywrightScraperError) as e:
            result["error"] = str(e)
            await self._log_execution(db, empresa.id, "error", str(e), start_time)
            logger.error(f"Scraper error for {empresa.slug}: {e}")

        except Exception as e:
            result["error"] = str(e)
            await self._log_execution(db, empresa.id, "error", str(e), start_time)
            logger.error(f"Unexpected error scraping {empresa.slug}: {e}")

        return result

    async def _get_scraper(self, empresa: Empresa) -> BaseScraper | None:
        """Get the appropriate scraper for a company."""
        scraper = get_scraper_for_empresa(
            empresa_slug=empresa.slug, empresa_id=empresa.id, base_url=empresa.site_url or ""
        )

        if not scraper:
            logger.warning(f"No scraper configured for {empresa.slug}")

        return scraper

    async def _find_or_create_rota(
        self,
        db: AsyncSession,
        empresa_id: int,
        rota_data: RotaScrapedData,
        empresa_slug: str | None = None,
    ) -> Rota:
        """Find an existing route or create a new one."""
        if not empresa_slug:
            empresa_slug = (
                await db.execute(select(Empresa.slug).where(Empresa.id == empresa_id))
            ).scalar_one_or_none()

        query = select(Rota).where(
            Rota.empresa_id == empresa_id, Rota.numero == rota_data["numero"]
        )
        result = await db.execute(query)
        rota = result.scalar_one_or_none()

        if rota:
            # Update existing route (observacoes handled separately via Gemini)
            rota.nome = rota_data["nome"]
            rota.slug = await resolve_unique_route_slug(
                db=db,
                numero=rota_data["numero"],
                nome=rota_data["nome"],
                empresa_slug=empresa_slug,
                exclude_rota_id=rota.id,
            )
            rota.origem = rota_data.get("origem")
            rota.destino = rota_data.get("destino")
            rota.tipo = rota_data.get("tipo")
            rota.descricao = rota_data.get("descricao")
        else:
            slug = await resolve_unique_route_slug(
                db=db,
                numero=rota_data["numero"],
                nome=rota_data["nome"],
                empresa_slug=empresa_slug,
            )
            # Create new route (observacoes handled separately via Gemini)
            rota = Rota(
                empresa_id=empresa_id,
                numero=rota_data["numero"],
                nome=rota_data["nome"],
                slug=slug,
                origem=rota_data.get("origem"),
                destino=rota_data.get("destino"),
                tipo=rota_data.get("tipo"),
                descricao=rota_data.get("descricao"),
            )
            db.add(rota)
            await db.flush()  # Get the ID

        return rota

    async def _log_execution(
        self,
        db: AsyncSession,
        empresa_id: int,
        status: str,
        detalhes: str,
        start_time: datetime,
        rotas: int | None = None,
        horarios: int | None = None,
    ):
        """Log the execution result."""
        duration = (utcnow() - start_time).total_seconds()

        log = LogExecucao(
            empresa_id=empresa_id,
            status=status,
            operacao="scraping",
            detalhes=detalhes,
            duracao_segundos=duration,
            rotas_atualizadas=rotas,
            horarios_atualizados=horarios,
        )
        db.add(log)
        await db.commit()
