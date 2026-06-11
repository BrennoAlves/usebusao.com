"""
Serviço de diff de horários.

Compara horários novos (scraping) com os existentes no banco
e aplica as mudanças, registrando cada alteração para histórico.

Usa pareamento inteligente: quando um horário é removido e outro
é adicionado no mesmo dia (dentro de 60min), registra como
"alteração de horário" em vez de remoção + adição separadas.
Agrupa mudanças idênticas entre dias (ex: "Seg a Sex").
"""

from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Final

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.timeutils import utcnow

from ..config import get_context_logger
from ..constants import get_dia_nome
from ..custom_types import DiffStats, HorarioScrapedData
from ..models import Horario, MudancaHorario, Rota
from ..utils.cache import cache_5m

# Threshold em minutos para parear remoção + adição como alteração de horário
_PAIRING_THRESHOLD_MIN: Final[int] = 60

# Abreviações dos dias para formatação compacta
_DIAS_ABREV: Final[dict[int, str]] = {
    0: "Seg",
    1: "Ter",
    2: "Qua",
    3: "Qui",
    4: "Sex",
    5: "Sáb",
    6: "Dom",
}


def _formatar_dias(dias: list[int]) -> str:
    """Formata lista de dias da semana em texto legível.

    Exemplos:
        [0,1,2,3,4] → "Seg a Sex"
        [0,1,2,3]   → "Seg a Qui"
        [5]          → "Sabado"
        [6]          → "Domingo"
        [5,6]        → "Sáb a Dom"
        [0,2,4]      → "Seg, Qua e Sex"
    """
    if not dias:
        return ""

    dias_sorted = sorted(dias)

    # Caso único: nome completo
    if len(dias_sorted) == 1:
        return get_dia_nome(dias_sorted[0])

    # Checar se são consecutivos
    is_consecutive = all(
        dias_sorted[i] + 1 == dias_sorted[i + 1] for i in range(len(dias_sorted) - 1)
    )

    if is_consecutive and len(dias_sorted) >= 2:
        return f"{_DIAS_ABREV[dias_sorted[0]]} a {_DIAS_ABREV[dias_sorted[-1]]}"

    # Não consecutivos: listar com vírgula e "e"
    nomes = [_DIAS_ABREV[d] for d in dias_sorted]
    if len(nomes) == 2:
        return f"{nomes[0]} e {nomes[1]}"
    return ", ".join(nomes[:-1]) + f" e {nomes[-1]}"


def _hora_to_minutes(hora_str: str) -> int:
    """Converte HH:MM para minutos desde meia-noite."""
    parts = hora_str.split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _parear_por_dia(
    removals: list[str], additions: list[str]
) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """Parea remoções com adições por proximidade temporal num mesmo dia.

    Returns:
        (paired, unpaired_removals, unpaired_additions)
        paired: lista de (hora_anterior, hora_nova)
    """
    if not removals or not additions:
        return [], list(removals), list(additions)

    # Ordenar por hora
    rem_sorted = sorted(removals, key=_hora_to_minutes)
    add_sorted = sorted(additions, key=_hora_to_minutes)

    paired: list[tuple[str, str]] = []
    used_additions: set[int] = set()

    for rem_hora in rem_sorted:
        rem_min = _hora_to_minutes(rem_hora)
        best_idx = -1
        best_diff = _PAIRING_THRESHOLD_MIN + 1

        for i, add_hora in enumerate(add_sorted):
            if i in used_additions:
                continue
            diff = abs(_hora_to_minutes(add_hora) - rem_min)
            if diff < best_diff:
                best_diff = diff
                best_idx = i

        if best_idx >= 0 and best_diff <= _PAIRING_THRESHOLD_MIN:
            paired.append((rem_hora, add_sorted[best_idx]))
            used_additions.add(best_idx)

    paired_removals = {p[0] for p in paired}
    paired_additions = {p[1] for p in paired}
    unpaired_rem = [h for h in rem_sorted if h not in paired_removals]
    unpaired_add = [h for h in add_sorted if h not in paired_additions]

    return paired, unpaired_rem, unpaired_add


async def _record_change(
    db: AsyncSession,
    rota_id: int,
    tipo: str,
    dia_semana: int | None = None,
    hora_anterior: str | None = None,
    hora_nova: str | None = None,
    detalhes: str | None = None,
) -> None:
    """Persiste um registro de mudança de horário no banco."""
    mudanca = MudancaHorario(
        rota_id=rota_id,
        data=utcnow(),
        tipo=tipo,
        dia_semana=dia_semana,
        hora_anterior=hora_anterior,
        hora_nova=hora_nova,
        detalhes=detalhes,
    )
    db.add(mudanca)


async def _update_horarios(
    db: AsyncSession, rota_id: int, new_horarios: list[HorarioScrapedData]
) -> None:
    """Substitui todos os horários da rota pelos novos."""
    await db.execute(delete(Horario).where(Horario.rota_id == rota_id))

    for h in new_horarios:
        horario = Horario(
            rota_id=rota_id,
            dia_semana=h["dia_semana"],
            hora=datetime.strptime(h["hora"], "%H:%M").time(),
            observacao=h.get("observacao"),
            nota=h.get("nota"),
        )
        db.add(horario)


async def compare_and_update_horarios(
    db: AsyncSession, rota_id: int, new_horarios: list[HorarioScrapedData]
) -> DiffStats:
    """Compara horários novos com os existentes e registra as mudanças."""
    logger = get_context_logger(rota_id=rota_id, operation="diff")

    query = select(Horario).where(Horario.rota_id == rota_id)
    result = await db.execute(query)
    existing = result.scalars().all()

    existing_map: dict[tuple[int, str], Horario] = {}
    for h in existing:
        hora_str = h.hora.strftime("%H:%M") if isinstance(h.hora, time) else str(h.hora)
        key = (h.dia_semana, hora_str)
        existing_map[key] = h

    new_map: dict[tuple[int, str], HorarioScrapedData] = {}
    for new_item in new_horarios:
        key = (new_item["dia_semana"], new_item["hora"])
        new_map[key] = new_item

    stats: DiffStats = {"adicoes": 0, "remocoes": 0, "alteracoes": 0}

    removals_by_day: dict[int, list[str]] = defaultdict(list)
    additions_by_day: dict[int, list[str]] = defaultdict(list)

    for key in existing_map:
        if key not in new_map:
            removals_by_day[key[0]].append(key[1])

    for key in new_map:
        if key not in existing_map:
            additions_by_day[key[0]].append(key[1])

    all_days = set(removals_by_day.keys()) | set(additions_by_day.keys())

    time_changes: dict[int, list[tuple[str, str]]] = defaultdict(list)
    pure_removals: dict[int, list[str]] = defaultdict(list)
    pure_additions: dict[int, list[str]] = defaultdict(list)

    for dia in all_days:
        paired, unp_rem, unp_add = _parear_por_dia(
            removals_by_day.get(dia, []),
            additions_by_day.get(dia, []),
        )
        time_changes[dia] = paired
        pure_removals[dia] = unp_rem
        pure_additions[dia] = unp_add

    change_groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for dia, pairs in time_changes.items():
        for old_h, new_h in pairs:
            change_groups[(old_h, new_h)].append(dia)

    removal_groups: dict[str, list[int]] = defaultdict(list)
    for dia, horas in pure_removals.items():
        for hora in horas:
            removal_groups[hora].append(dia)

    addition_groups: dict[str, list[int]] = defaultdict(list)
    for dia, horas in pure_additions.items():
        for hora in horas:
            addition_groups[hora].append(dia)

    for (old_hora, new_hora), dias in change_groups.items():
        stats["alteracoes"] += len(dias)
        dias_str = _formatar_dias(dias)
        await _record_change(
            db,
            rota_id=rota_id,
            tipo=MudancaHorario.TIPO_ALTERACAO_HORARIO,
            dia_semana=dias[0] if len(dias) == 1 else None,
            hora_anterior=old_hora,
            hora_nova=new_hora,
            detalhes=f"Horário alterado: {old_hora} → {new_hora} ({dias_str})",
        )
        logger.info(f"Time change: {old_hora} → {new_hora} ({dias_str})")

    for hora, dias in removal_groups.items():
        stats["remocoes"] += len(dias)
        dias_str = _formatar_dias(dias)
        await _record_change(
            db,
            rota_id=rota_id,
            tipo=MudancaHorario.TIPO_REMOCAO,
            dia_semana=dias[0] if len(dias) == 1 else None,
            hora_anterior=hora,
            detalhes=f"Horário removido: {hora} ({dias_str})",
        )
        logger.info(f"Removal: {hora} ({dias_str})")

    for hora, dias in addition_groups.items():
        stats["adicoes"] += len(dias)
        dias_str = _formatar_dias(dias)
        await _record_change(
            db,
            rota_id=rota_id,
            tipo=MudancaHorario.TIPO_ADICAO,
            dia_semana=dias[0] if len(dias) == 1 else None,
            hora_nova=hora,
            detalhes=f"Novo horário: {hora} ({dias_str})",
        )
        logger.info(f"Addition: {hora} ({dias_str})")

    for key in set(existing_map.keys()) & set(new_map.keys()):
        existing_h = existing_map[key]
        new_h = new_map[key]

        obs_changed = existing_h.observacao != new_h.get("observacao")
        nota_changed = existing_h.nota != new_h.get("nota")

        if obs_changed or nota_changed:
            stats["alteracoes"] += 1
            detalhes_parts = []
            if obs_changed:
                detalhes_parts.append(
                    f"Observação alterada de '{existing_h.observacao}' para '{new_h.get('observacao')}'"
                )
            if nota_changed:
                detalhes_parts.append(
                    f"Nota alterada de '{existing_h.nota}' para '{new_h.get('nota')}'"
                )
            await _record_change(
                db,
                rota_id=rota_id,
                tipo=MudancaHorario.TIPO_ALTERACAO,
                dia_semana=key[0],
                hora_anterior=key[1],
                hora_nova=key[1],
                detalhes=" | ".join(detalhes_parts),
            )
            logger.info(f"Modification detected: {key}")

    if stats["adicoes"] > 0 or stats["remocoes"] > 0 or stats["alteracoes"] > 0:
        await _update_horarios(db, rota_id, new_horarios)
        logger.info(f"Updated schedules: {stats}")

    return stats


async def cleanup_old_changes(db: AsyncSession, days: int = 30) -> None:
    """Remove mudanças mais antigas que N dias."""
    cutoff = utcnow() - timedelta(days=days)
    await db.execute(delete(MudancaHorario).where(MudancaHorario.data < cutoff))


@cache_5m
async def get_recent_changes(
    db: AsyncSession, empresa_id: int | None = None, days: int = 7, limit: int = 50
) -> list[MudancaHorario]:
    """Retorna mudanças recentes, opcionalmente filtradas por empresa."""
    cutoff = utcnow() - timedelta(days=days)
    query = (
        select(MudancaHorario)
        .options(selectinload(MudancaHorario.rota).selectinload(Rota.empresa))
        .where(MudancaHorario.data >= cutoff)
        .order_by(MudancaHorario.data.desc())
        .limit(limit)
    )

    if empresa_id:
        query = query.join(Rota).where(Rota.empresa_id == empresa_id)

    result = await db.execute(query)
    return result.scalars().all()
