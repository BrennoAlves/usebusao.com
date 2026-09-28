"""
Orquestrador de scraping.

`scrape_empresas` recebe **todos** os colaboradores por argumento: como obter o
scraper da empresa, como limpar observações brutas (hoje via Gemini) e qual é a
data de hoje. Nada é construído por dentro — quem abre a sessão e monta os
colaboradores reais é o adapter em `scheduler.py::executar_scraping`.

Consequência prática: o fluxo inteiro (scrapers de verdade, IA, diff) é
alcançável por teste passando dublês nesses argumentos, sem monkeypatch.
"""

from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.timeutils import utcnow

from ..config import get_logger
from ..custom_types import (
    HorarioScrapedData,
    RotaScrapedData,
    ScrapeResult,
    ScrapingDetail,
    ScrapingResults,
)
from ..models import Empresa, Horario, LogExecucao, ProblemaRota, Rota
from ..scrapers.constants import SKIP_ROUTES
from ..scrapers.errors import ScraperError
from .diff import compare_and_update_horarios
from .slug_service import resolve_unique_route_slug

logger = get_logger()


class Scraper(Protocol):
    """Interface mínima que o orquestrador exige de um scraper de empresa.

    Deliberadamente menor que a base concreta (`PlaywrightBaseScraper`): fetch,
    retry e parsing são detalhes de implementação que não aparecem aqui.
    """

    async def __aenter__(self) -> "Scraper": ...

    async def __aexit__(self, exc_type, exc, tb) -> bool | None: ...

    async def scrape_all(self) -> ScrapeResult: ...

    def validate_rota(self, rota: RotaScrapedData) -> bool: ...

    def validate_horario(self, horario: HorarioScrapedData) -> bool: ...


# Colaboradores injetados pelo adapter.
ObterScraper = Callable[[Empresa], Scraper | None]
ProcessarObservacoes = Callable[[str], Awaitable[str | None]]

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


# Trava de `_desativar_rotas_fora_da_fonte`: mais sumidas que isso numa
# execução é página quebrada, não linha extinta.
_MAX_SUMIDAS_POR_EXECUCAO = 2
_FRACAO_MAX_SUMIDAS = 0.2
# Começo do aviso da trava — é por ele que o aviso não se repete a cada execução.
_AVISO_SUMICO_EM_MASSA = "[AUTOMÁTICO] Linha sumiu da lista do site da viação"


def _looks_raw(text: str) -> bool:
    """Indica se a observação parece texto bruto de PDF, ainda não tratado."""
    return any(ind in text for ind in _RAW_OBS_INDICATORS)


async def scrape_empresas(
    db: AsyncSession,
    empresas: Sequence[Empresa],
    *,
    obter_scraper: ObterScraper,
    processar_observacoes: ProcessarObservacoes,
    hoje: date,
) -> ScrapingResults:
    """Executa o scraping das empresas recebidas, agregando sucessos e erros."""
    results: ScrapingResults = {
        "success": 0,
        "errors": 0,
        "details": [],
    }

    for empresa in empresas:
        try:
            detalhe = await _scrape_empresa(
                db,
                empresa,
                obter_scraper=obter_scraper,
                processar_observacoes=processar_observacoes,
                hoje=hoje,
            )
        except Exception as e:
            # Rede de segurança: `_scrape_empresa` já trata as próprias falhas,
            # mas o commit do log de erro ainda pode estourar. Uma empresa
            # quebrada não pode derrubar as demais.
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
            continue

        if detalhe["success"]:
            results["success"] += 1
        else:
            results["errors"] += 1
        results["details"].append(detalhe)

    return results


async def _scrape_empresa(
    db: AsyncSession,
    empresa: Empresa,
    *,
    obter_scraper: ObterScraper,
    processar_observacoes: ProcessarObservacoes,
    hoje: date,
) -> ScrapingDetail:
    """Lógica interna de scraping para uma empresa."""
    start_time = utcnow()
    result: ScrapingDetail = {
        "empresa_id": empresa.id,
        "empresa_slug": empresa.slug,
        "success": False,
        "rotas_updated": 0,
        "horarios_updated": 0,
    }

    try:
        scraper = obter_scraper(empresa)

        if not scraper:
            logger.warning(f"No scraper configured for {empresa.slug}")
            result["error"] = "No scraper configured for this company"
            await _log_execution(db, empresa.id, "error", result["error"], start_time)
            return result

        async with scraper:
            scrape_result = await scraper.scrape_all()

        hashes = scrape_result.get("hashes", {})

        for rota_data in scrape_result["rotas"]:
            # Pular rotas com override manual temporário
            skip_until = SKIP_ROUTES.get(str(rota_data.get("numero", "")))
            if skip_until and hoje <= skip_until:
                logger.info(
                    f"Rota {rota_data['numero']} ignorada (override manual até {skip_until})"
                )
                continue

            if not scraper.validate_rota(rota_data):
                continue

            rota = await _find_or_create_rota(
                db,
                empresa.id,
                rota_data,
                empresa_slug=empresa.slug,
            )

            new_hash = hashes.get(rota_data["numero"])
            if new_hash and rota.content_hash == new_hash:
                logger.debug(f"Route {rota_data['numero']} unchanged (hash match), skipping")
                # Conteúdo igual não significa observação tratada: se ficou texto
                # bruto de uma execução anterior, reprocessa mesmo assim.
                await _reprocessar_obs_bruta(rota, processar_observacoes)
                continue

            # A observação bruta do PDF passa pelo Gemini. Com ele fora do ar, o
            # fallback devolve o texto cru; se a rota já tem observação limpa, ela
            # fica, e o hash não é gravado para a próxima execução tentar de novo —
            # senão o site mostraria a legenda crua do PDF até o PDF mudar.
            raw_obs = rota_data.get("observacoes")
            if raw_obs:
                try:
                    processed_obs = await processar_observacoes(raw_obs)
                    if (
                        processed_obs
                        and _looks_raw(processed_obs)
                        and rota.observacoes
                        and not _looks_raw(rota.observacoes)
                    ):
                        logger.warning(
                            f"Rota {rota_data['numero']}: observação voltou crua do Gemini — "
                            "mantendo a limpa e tentando de novo na próxima execução"
                        )
                        new_hash = None
                    elif processed_obs:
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

            horarios = scrape_result["horarios"].get(rota_data["numero"], [])
            if horarios:
                valid_horarios = [h for h in horarios if scraper.validate_horario(h)]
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

                    stats = await compare_and_update_horarios(db, rota.id, valid_horarios)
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

            if new_hash:
                rota.content_hash = new_hash

        listadas = scrape_result.get("listadas")
        if listadas:
            result["rotas_updated"] += await _desativar_rotas_fora_da_fonte(
                db, empresa, set(listadas)
            )

        # Limpa observações brutas de rotas que não vieram neste scraping
        all_rotas_result = await db.execute(select(Rota).where(Rota.empresa_id == empresa.id))
        for rota in all_rotas_result.scalars():
            await _reprocessar_obs_bruta(rota, processar_observacoes)

        empresa.ultima_atualizacao = utcnow()
        await db.commit()

        result["success"] = True
        await _log_execution(
            db,
            empresa.id,
            "success",
            f"Updated {result['rotas_updated']} routes, {result['horarios_updated']} schedule changes",
            start_time,
            result["rotas_updated"],
            result["horarios_updated"],
        )

    except ScraperError as e:
        result["error"] = str(e)
        await _log_execution(db, empresa.id, "error", str(e), start_time)
        logger.error(f"Scraper error for {empresa.slug}: {e}")

    except Exception as e:
        result["error"] = str(e)
        await _log_execution(db, empresa.id, "error", str(e), start_time)
        logger.error(f"Unexpected error scraping {empresa.slug}: {e}")

    return result


async def _desativar_rotas_fora_da_fonte(
    db: AsyncSession, empresa: Empresa, listadas: set[str]
) -> int:
    """Desativa rota ativa que a viação deixou de publicar; devolve quantas.

    Rota que some do site nunca volta com "0 horários" — simplesmente não vem
    —, então sem isto ela ficava no ar para sempre com a grade velha (a 3704
    da Presidente ficou meses assim, com o PDF dando 404). Os horários ficam
    preservados e o admin é avisado; se a linha voltar à listagem com
    horários, o scraping a reativa sozinho. Para isso o hash do PDF é zerado:
    a linha costuma voltar com o mesmo PDF, e o atalho "hash igual, nada
    mudou" pularia a reativação.

    Sumiço de mais de ``max(2, 20% das ativas)`` linhas numa execução só pode
    ser página quebrada, então nada é desativado — mas pode ser extinção de
    verdade (linhas passando para outra viação), e aí ficariam no ar para
    sempre. Cada linha sumida ganha um aviso no painel, um só enquanto
    estiver pendente, para o admin decidir.
    """
    ativas = (
        (await db.execute(select(Rota).where(Rota.empresa_id == empresa.id, Rota.ativa.is_(True))))
        .scalars()
        .all()
    )
    sumidas = [r for r in ativas if r.numero not in listadas and not r.horarios_fixos]
    if not sumidas:
        return 0
    limite = max(_MAX_SUMIDAS_POR_EXECUCAO, len(ativas) * _FRACAO_MAX_SUMIDAS)
    if len(sumidas) > limite:
        logger.warning(
            f"{empresa.slug}: {len(sumidas)} de {len(ativas)} linhas ativas sumiram da fonte "
            f"— listagem suspeita, nenhuma rota desativada"
        )
        ja_avisadas = set(
            (
                await db.execute(
                    select(ProblemaRota.rota_id).where(
                        ProblemaRota.rota_id.in_([r.id for r in sumidas]),
                        ProblemaRota.resolvido.is_(False),
                        ProblemaRota.texto.startswith(_AVISO_SUMICO_EM_MASSA, autoescape=True),
                    )
                )
            ).scalars()
        )
        for rota in sumidas:
            if rota.id not in ja_avisadas:
                db.add(
                    ProblemaRota(
                        rota_id=rota.id,
                        texto=f"{_AVISO_SUMICO_EM_MASSA} junto com outras {len(sumidas) - 1} "
                        f"de {len(ativas)} linhas ativas. Como pode ser a página da viação "
                        "quebrada, nada foi desativado — confira se as linhas foram extintas "
                        "e desative à mão.",
                        ip_origem="sistema",
                    )
                )
        return 0

    for rota in sumidas:
        logger.warning(f"Rota {rota.numero} ({empresa.slug}) sumiu da fonte — desativando")
        rota.ativa = False
        rota.content_hash = None
        db.add(
            ProblemaRota(
                rota_id=rota.id,
                texto="[AUTOMÁTICO] Rota desativada: não aparece mais na lista de linhas do "
                "site da viação. Horários preservados — confira se a linha foi extinta ou "
                "mudou de número.",
                ip_origem="sistema",
            )
        )
    return len(sumidas)


async def _reprocessar_obs_bruta(rota: Rota, processar_observacoes: ProcessarObservacoes) -> None:
    """Reprocessa a observação da rota se ela ainda parecer texto bruto de PDF.

    Falha do processador não interrompe o scraping — apenas fica logada.
    """
    if not rota.observacoes or not _looks_raw(rota.observacoes):
        return

    try:
        processed = await processar_observacoes(rota.observacoes)
    except Exception as e:
        logger.warning(f"Falha ao reprocessar observação da rota {rota.numero}: {e}")
        return

    if processed and processed != rota.observacoes:
        rota.observacoes = processed
        logger.info(f"Route {rota.numero} obs re-processed via Gemini")


async def _find_or_create_rota(
    db: AsyncSession,
    empresa_id: int,
    rota_data: RotaScrapedData,
    empresa_slug: str | None = None,
) -> Rota:
    """Busca rota existente ou cria uma nova a partir dos dados do scraper."""
    if not empresa_slug:
        empresa_slug = (
            await db.execute(select(Empresa.slug).where(Empresa.id == empresa_id))
        ).scalar_one_or_none()

    query = select(Rota).where(Rota.empresa_id == empresa_id, Rota.numero == rota_data["numero"])
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    if rota:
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
        await db.flush()  # garante que rota.id existe antes de retornar

    return rota


async def _log_execution(
    db: AsyncSession,
    empresa_id: int,
    status: str,
    detalhes: str,
    start_time: datetime,
    rotas: int | None = None,
    horarios: int | None = None,
):
    """Persiste o resultado da execução no log.

    Roda na mesma sessão do scraping de propósito: no caminho de sucesso o log
    entra junto com o trabalho já commitado. No caminho de erro, porém, a sessão
    pode estar inválida (a falha veio do próprio banco) — aí desfazemos a
    transação morta e gravamos o log numa limpa, senão o registro se perderia
    justamente quando ele é mais útil.
    """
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
    try:
        await db.commit()
    except SQLAlchemyError:
        await db.rollback()
        db.add(log)
        await db.commit()
