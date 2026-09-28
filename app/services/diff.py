"""
Serviço de diff de horários.

Compara horários novos (scraping) com os existentes no banco
e aplica as mudanças, registrando cada alteração para histórico.

Um horário é identificado por dia, sentido e hora. O sentido
(``observacao``, "Saída de X") faz parte da identidade porque a mesma hora
costuma existir nas duas pontas da linha: sem ele, as duas saídas caíam na
mesma chave e a mudança num lado só passava em branco — a saída removida
continuava no ar.

Usa pareamento inteligente: quando um horário é removido e outro
é adicionado no mesmo dia e sentido (dentro de 60min), registra como
"alteração de horário" em vez de remoção + adição separadas.
Agrupa mudanças idênticas entre dias (ex: "Seg a Sex").
"""

from collections import Counter, defaultdict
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
    dias: list[int] | None = None,
) -> None:
    """Persiste um registro de mudança de horário no banco."""
    mudanca = MudancaHorario(
        rota_id=rota_id,
        data=utcnow(),
        tipo=tipo,
        dia_semana=dia_semana,
        dias=",".join(str(d) for d in sorted(dias)) if dias else None,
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


# (dia_semana, sentido, "HH:MM") — ver docstring do módulo.
Chave = tuple[int, str | None, str]


def _hora_str(hora: time | str) -> str:
    return hora.strftime("%H:%M") if isinstance(hora, time) else str(hora)[:5]


def _sentidos_por_dias(
    por_sentido: dict[str | None, list[int]],
) -> list[tuple[list[int], list[str]]]:
    """Junta num registro só os sentidos em que a mesma mudança caiu nos mesmos dias.

    A mesma hora costuma mudar nas duas pontas de uma vez; sem isso o
    "Mudou recentemente" mostraria a frase repetida.
    """
    por_dias: dict[tuple[int, ...], list[str]] = defaultdict(list)
    for sentido, dias in por_sentido.items():
        por_dias[tuple(sorted(dias))].append(sentido or "")
    return [(list(dias), sorted(s for s in sentidos if s)) for dias, sentidos in por_dias.items()]


def _descrever_quando(dias: list[int], sentidos: list[str]) -> str:
    """``(Seg a Sex)`` ou ``(Seg a Sex — Saída de X, Saída de Y)``."""
    dias_str = _formatar_dias(dias)
    return f"({dias_str} — {', '.join(sentidos)})" if sentidos else f"({dias_str})"


def _achar_renomeacoes(
    removidas: list[Chave], adicionadas: list[Chave], antigos: set, novos: set
) -> list[tuple[Chave, Chave]]:
    """Pares (removida, adicionada) que são só o rótulo do sentido trocando de nome.

    Só vale quando o rótulo antigo sumiu da grade e o novo não existia — como
    "Saída da Cidade" virando "Saída de TIJUCO" quando o scraper aprende a
    origem. Se os dois rótulos continuam existindo, a hora mudou de lado de
    verdade e é remoção num sentido + adição no outro.
    """
    pares = []
    livres = [a for a in adicionadas if a[1] not in antigos]
    for rem in removidas:
        if rem[1] in novos:
            continue
        alvo = next((a for a in livres if a[0] == rem[0] and a[2] == rem[2]), None)
        if alvo:
            pares.append((rem, alvo))
            livres.remove(alvo)
    return pares


async def compare_and_update_horarios(
    db: AsyncSession, rota_id: int, new_horarios: list[HorarioScrapedData]
) -> DiffStats:
    """Compara horários novos com os existentes, registra as mudanças e grava a grade nova."""
    logger = get_context_logger(rota_id=rota_id, operation="diff")

    query = select(Horario).where(Horario.rota_id == rota_id)
    result = await db.execute(query)
    existing = result.scalars().all()

    existing_map: dict[Chave, Horario] = {
        (h.dia_semana, h.observacao, _hora_str(h.hora)): h for h in existing
    }
    new_map: dict[Chave, HorarioScrapedData] = {
        (h["dia_semana"], h.get("observacao"), h["hora"]): h for h in new_horarios
    }

    stats: DiffStats = {"adicoes": 0, "remocoes": 0, "alteracoes": 0}

    removidas = [k for k in existing_map if k not in new_map]
    adicionadas = [k for k in new_map if k not in existing_map]

    renomeacoes = _achar_renomeacoes(
        removidas,
        adicionadas,
        antigos={k[1] for k in existing_map},
        novos={k[1] for k in new_map},
    )
    for rem, add in renomeacoes:
        removidas.remove(rem)
        adicionadas.remove(add)

    # Pareamento de hora mudada: só dentro do mesmo dia e do mesmo sentido.
    rem_por_grupo: dict[tuple[int, str | None], list[str]] = defaultdict(list)
    add_por_grupo: dict[tuple[int, str | None], list[str]] = defaultdict(list)
    for dia, sentido, hora in removidas:
        rem_por_grupo[(dia, sentido)].append(hora)
    for dia, sentido, hora in adicionadas:
        add_por_grupo[(dia, sentido)].append(hora)

    # (hora_anterior, hora_nova) / hora → sentido → dias
    change_groups: dict[tuple[str, str], dict[str | None, list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )
    removal_groups: dict[str, dict[str | None, list[int]]] = defaultdict(lambda: defaultdict(list))
    addition_groups: dict[str, dict[str | None, list[int]]] = defaultdict(lambda: defaultdict(list))

    for dia, sentido in rem_por_grupo.keys() | add_por_grupo.keys():
        paired, unp_rem, unp_add = _parear_por_dia(
            rem_por_grupo.get((dia, sentido), []),
            add_por_grupo.get((dia, sentido), []),
        )
        for old_h, new_h in paired:
            change_groups[(old_h, new_h)][sentido].append(dia)
        for hora in unp_rem:
            removal_groups[hora][sentido].append(dia)
        for hora in unp_add:
            addition_groups[hora][sentido].append(dia)

    for (old_hora, new_hora), por_sentido in change_groups.items():
        stats["alteracoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            await _record_change(
                db,
                rota_id=rota_id,
                tipo=MudancaHorario.TIPO_ALTERACAO_HORARIO,
                dia_semana=dias[0] if len(dias) == 1 else None,
                dias=dias,
                hora_anterior=old_hora,
                hora_nova=new_hora,
                detalhes=f"Horário alterado: {old_hora} → {new_hora} {quando}",
            )
            logger.info(f"Time change: {old_hora} → {new_hora} {quando}")

    for hora, por_sentido in removal_groups.items():
        stats["remocoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            await _record_change(
                db,
                rota_id=rota_id,
                tipo=MudancaHorario.TIPO_REMOCAO,
                dia_semana=dias[0] if len(dias) == 1 else None,
                dias=dias,
                hora_anterior=hora,
                detalhes=f"Horário removido: {hora} {quando}",
            )
            logger.info(f"Removal: {hora} {quando}")

    for hora, por_sentido in addition_groups.items():
        stats["adicoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            await _record_change(
                db,
                rota_id=rota_id,
                tipo=MudancaHorario.TIPO_ADICAO,
                dia_semana=dias[0] if len(dias) == 1 else None,
                dias=dias,
                hora_nova=hora,
                detalhes=f"Novo horário: {hora} {quando}",
            )
            logger.info(f"Addition: {hora} {quando}")

    # Mesma saída com rótulo de sentido renomeado e/ou nota diferente.
    pares_iguais = [(k, k) for k in existing_map.keys() & new_map.keys()]
    for chave_antiga, chave_nova in sorted(renomeacoes + pares_iguais, key=str):
        existing_h = existing_map[chave_antiga]
        new_h = new_map[chave_nova]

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
                dia_semana=chave_antiga[0],
                hora_anterior=chave_antiga[2],
                hora_nova=chave_nova[2],
                detalhes=" | ".join(detalhes_parts),
            )
            logger.info(f"Modification detected: {chave_antiga} -> {chave_nova}")

    # A grade gravada tem que ser exatamente a raspada. A decisão de regravar
    # olha o conteúdo inteiro, não os contadores acima: se o registro de
    # mudanças deixar passar algum caso, o dado publicado continua certo.
    conteudo_antigo = Counter(
        (h.dia_semana, h.observacao, _hora_str(h.hora), h.nota) for h in existing
    )
    conteudo_novo = Counter(
        (h["dia_semana"], h.get("observacao"), h["hora"], h.get("nota")) for h in new_horarios
    )
    if conteudo_antigo != conteudo_novo:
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
