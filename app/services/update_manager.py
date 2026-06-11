"""
Gerenciador de atualizações de dados.

Coordena o fluxo de scraping → diff → atualização do banco,
garantindo que mudanças sejam registradas e logs mantidos.
"""

import logging
from datetime import UTC, datetime, time

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Empresa, Horario, LogLevel, Rota, SyncLog
from app.services.slug_service import resolve_unique_route_slug

logger = logging.getLogger(__name__)


async def _log_sync(
    db: AsyncSession,
    level: LogLevel,
    message: str,
    route_number: str | None = None,
    details: str | None = None,
) -> None:
    """Salva entrada de log de sincronização no banco e espelha no console."""
    log_entry = SyncLog(
        level=level,
        route_number=route_number,
        message=message,
        details=details,
        created_at=datetime.now(UTC),
    )
    db.add(log_entry)
    # flush imediato: garante persistência mesmo que o caller faça rollback depois
    await db.flush()

    if level == LogLevel.ERROR:
        logger.error(f"[{route_number}] {message}")
    elif level == LogLevel.WARNING:
        logger.warning(f"[{route_number}] {message}")
    else:
        logger.info(f"[{route_number}] {message}")


def _insert_schedules(db: AsyncSession, rota_id: int, schedules_data: list[dict]) -> None:
    """Insere horários no banco para a rota; ignora entradas com hora inválida."""
    for h in schedules_data:
        hora_str = h.get("hora", "00:00")
        try:
            hora_parts = hora_str.split(":")
            hora_obj = time(int(hora_parts[0]), int(hora_parts[1]))
        except (ValueError, IndexError):
            continue

        horario = Horario(
            rota_id=rota_id,
            dia_semana=h.get("dia_semana", 0),
            hora=hora_obj,
            observacao=h.get("observacao"),
            nota=h.get("nota"),
        )
        db.add(horario)


async def update_route(
    db: AsyncSession,
    empresa: Empresa,
    route_data: dict,
    schedules_data: list[dict],
) -> bool:
    """
    Tenta atualizar uma rota com validações de segurança.

    Rejeita atualizações sem horários ou com queda brusca (>50% de perda).
    Retorna True se a rota foi criada ou atualizada com sucesso.
    """
    numero = route_data.get("numero")
    if not numero:
        await _log_sync(db, LogLevel.ERROR, "Dados de rota sem número identificador.")
        return False

    # Validação 1: rota sem horários indica falha de parsing
    if not schedules_data:
        await _log_sync(
            db,
            LogLevel.ERROR,
            f"Atualização rejeitada: Rota {numero} não tem horários coletados.",
            route_number=numero,
            details="O scraper retornou 0 horários. Isso indica falha no PDF ou mudança de layout.",
        )
        return False

    query = (
        select(Rota)
        .where(Rota.empresa_id == empresa.id, Rota.numero == str(numero))
        .options(selectinload(Rota.horarios))
    )

    result = await db.execute(query)
    existing_route = result.scalar_one_or_none()

    if existing_route:
        old_count = len(existing_route.horarios)
        new_count = len(schedules_data)

        # Validação 2: queda brusca (>50%) sinaliza erro de extração
        if old_count > 0 and new_count < (old_count * 0.5):
            await _log_sync(
                db,
                LogLevel.ERROR,
                f"Atualização suspeita rejeitada: Queda brusca de horários ({old_count} -> {new_count}).",
                route_number=numero,
                details="Segurança ativada. Verifique manualamente o PDF.",
            )
            return False

        existing_route.nome = route_data.get("nome", existing_route.nome)
        existing_route.slug = await resolve_unique_route_slug(
            db=db,
            numero=existing_route.numero,
            nome=existing_route.nome,
            empresa_slug=empresa.slug,
            exclude_rota_id=existing_route.id,
        )
        existing_route.origem = route_data.get("origem", existing_route.origem)
        existing_route.destino = route_data.get("destino", existing_route.destino)
        existing_route.tipo = route_data.get("tipo", existing_route.tipo)
        existing_route.descricao = route_data.get("descricao", existing_route.descricao)
        if route_data.get("observacoes"):
            existing_route.observacoes = route_data["observacoes"]

        await db.execute(delete(Horario).where(Horario.rota_id == existing_route.id))
        _insert_schedules(db, existing_route.id, schedules_data)

        await _log_sync(
            db,
            LogLevel.INFO,
            f"Rota {numero} atualizada com sucesso ({new_count} horários).",
            route_number=numero,
        )
        return True

    else:
        nome_rota = route_data.get("nome", f"Linha {numero}")
        slug = await resolve_unique_route_slug(
            db=db,
            numero=str(numero),
            nome=nome_rota,
            empresa_slug=empresa.slug,
        )
        new_route = Rota(
            empresa_id=empresa.id,
            numero=str(numero),
            nome=nome_rota,
            slug=slug,
            origem=route_data.get("origem"),
            destino=route_data.get("destino"),
            tipo=route_data.get("tipo", "urbano"),
            descricao=route_data.get("descricao"),
            observacoes=route_data.get("observacoes"),
            ativa=True,
        )
        db.add(new_route)
        await db.flush()

        _insert_schedules(db, new_route.id, schedules_data)

        await _log_sync(
            db,
            LogLevel.INFO,
            f"Nova rota {numero} criada com sucesso ({len(schedules_data)} horários).",
            route_number=numero,
        )
        return True
