"""
Serviço de diff de horários.

Compara horários novos (scraping) com os existentes no banco
e aplica as mudanças, registrando cada alteração para histórico.

Um horário é identificado por dia, sentido e hora. O sentido
(``observacao``, "Saída de X") faz parte da identidade porque a mesma hora
costuma existir nas duas pontas da linha: sem ele, as duas saídas caíam na
mesma chave e a mudança num lado só passava em branco — a saída removida
continuava no ar.

A mesma chave pode ter várias saídas (a 103 tem três 06:20 saindo do Tijuco,
cada uma com a sua nota), então cada chave guarda uma lista: saída a mais ou
a menos vira adição ou remoção, e nota diferente na mesma quantidade vira
"Nota alterada".

Usa pareamento inteligente: quando um horário é removido e outro
é adicionado no mesmo dia e sentido (dentro de 60min), registra como
"alteração de horário" em vez de remoção + adição separadas.
Agrupa mudanças idênticas entre dias (ex: "Seg a Sex").
"""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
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
from .quadro_horarios import formatar_hora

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

    A mesma hora pode aparecer mais de uma vez (várias saídas no mesmo
    horário); o controle é por posição, para que parear uma cópia não leve as
    outras junto.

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
    used_removals: set[int] = set()
    used_additions: set[int] = set()

    for r, rem_hora in enumerate(rem_sorted):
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
            used_removals.add(r)
            used_additions.add(best_idx)

    unpaired_rem = [h for r, h in enumerate(rem_sorted) if r not in used_removals]
    unpaired_add = [h for i, h in enumerate(add_sorted) if i not in used_additions]

    return paired, unpaired_rem, unpaired_add


def _registro(
    tipo: str,
    dias: list[int],
    detalhes: str,
    hora_anterior: str | None = None,
    hora_nova: str | None = None,
    sentidos: list[str] | None = None,
) -> dict:
    """Os campos de um ``MudancaHorario``, sem rota nem data — quem grava completa."""
    return {
        "tipo": tipo,
        "dia_semana": dias[0] if len(dias) == 1 else None,
        "dias": ",".join(str(d) for d in sorted(dias)) if dias else None,
        "hora_anterior": hora_anterior,
        "hora_nova": hora_nova,
        "detalhes": detalhes,
        "sentidos": json.dumps(sentidos, ensure_ascii=False) if sentidos else None,
    }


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
# Uma saída no diff: (chave, nota, linha do banco ou dict raspado).
Saida = tuple[Chave, str | None, object]


def _saidas_por_chave(saidas: Iterable[Saida]) -> dict[Chave, list[Saida]]:
    """Agrupa as saídas por chave, em lista — a mesma chave pode ter várias.

    Saída idêntica (mesma chave e mesma nota) conta uma vez: a tela também a
    mostra uma vez só, então linha duplicada no banco não é saída a mais.
    """
    grupos: dict[Chave, list[Saida]] = defaultdict(list)
    vistas: set[tuple[Chave, str | None]] = set()
    for saida in saidas:
        chave, nota, _ = saida
        if (chave, nota) in vistas:
            continue
        vistas.add((chave, nota))
        grupos[chave].append(saida)
    return grupos


def _casar_por_nota(
    antigas: list[Saida], novas: list[Saida]
) -> tuple[list[tuple[Saida, Saida]], list[Saida], list[Saida]]:
    """Casa as saídas antigas com as novas: nota igual com nota igual, o resto em ordem.

    Devolve ``(pares, sobra_antiga, sobra_nova)``. Par de notas diferentes é
    "Nota alterada"; sobra é saída a menos (remoção) ou a mais (adição).
    """
    restantes = list(novas)
    pares: list[tuple[Saida, Saida]] = []
    sobra_antiga: list[Saida] = []
    for antiga in antigas:
        igual = next((n for n in restantes if n[1] == antiga[1]), None)
        if igual is None:
            sobra_antiga.append(antiga)
        else:
            pares.append((antiga, igual))
            restantes = [n for n in restantes if n is not igual]
    sobra_antiga.sort(key=lambda s: s[1] or "")
    restantes.sort(key=lambda s: s[1] or "")
    n = min(len(sobra_antiga), len(restantes))
    pares += list(zip(sobra_antiga[:n], restantes[:n], strict=True))
    return pares, sobra_antiga[n:], restantes[n:]


def _sentidos_por_dias(
    por_sentido: dict[str | None, list[int]],
) -> list[tuple[list[int], list[str]]]:
    """Junta num registro só os sentidos em que a mesma mudança caiu nos mesmos dias.

    A mesma hora costuma mudar nas duas pontas de uma vez; sem isso o
    "Mudou recentemente" mostraria a frase repetida. Um dia pode aparecer
    repetido (duas saídas na mesma hora); na frase ele conta uma vez.
    """
    por_dias: dict[tuple[int, ...], list[str]] = defaultdict(list)
    for sentido, dias in por_sentido.items():
        por_dias[tuple(sorted(set(dias)))].append(sentido or "")
    return [(list(dias), sorted(s for s in sentidos if s)) for dias, sentidos in por_dias.items()]


def _descrever_quando(dias: list[int], sentidos: list[str]) -> str:
    """``(Seg a Sex)`` ou ``(Seg a Sex — Saída de X, Saída de Y)``."""
    dias_str = _formatar_dias(dias)
    return f"({dias_str} — {', '.join(sentidos)})" if sentidos else f"({dias_str})"


def _achar_renomeacoes(
    removidas: list[Saida], adicionadas: list[Saida], antigos: set, novos: set
) -> list[tuple[Saida, Saida]]:
    """Pares (removida, adicionada) que são só o rótulo do sentido trocando de nome.

    Só vale quando o rótulo antigo sumiu da grade e o novo não existia — como
    "Saída da Cidade" virando "Saída de TIJUCO" quando o scraper aprende a
    origem. Se os dois rótulos continuam existindo, a hora mudou de lado de
    verdade e é remoção num sentido + adição no outro.

    Quando os dois rótulos mudam de uma vez, a mesma hora costuma existir nas
    duas pontas; parear hora a hora cruzava os sentidos. Por isso primeiro se
    decide qual rótulo novo é cada antigo — pelo número de (dia, hora) em
    comum, um para um, maior contagem primeiro — e só então se pareia, dentro
    de cada par de rótulos.
    """

    def por_rotulo(saidas: list[Saida], rotulos: set) -> dict:
        grupos: dict = defaultdict(lambda: defaultdict(list))
        for saida in saidas:
            (dia, rotulo, hora), _, _ = saida
            if rotulo in rotulos:
                grupos[rotulo][(dia, hora)].append(saida)
        return grupos

    rem = por_rotulo(removidas, {s[0][1] for s in removidas} - novos)
    add = por_rotulo(adicionadas, {s[0][1] for s in adicionadas} - antigos)

    candidatos = []
    for antigo, horas_antigas in rem.items():
        for novo, horas_novas in add.items():
            comum = sum(
                min(len(horas_antigas[dh]), len(horas_novas[dh]))
                for dh in horas_antigas.keys() & horas_novas.keys()
            )
            if comum:
                candidatos.append((comum, antigo, novo))
    candidatos.sort(key=lambda c: (-c[0], str(c[1]), str(c[2])))

    mapa: dict = {}
    for _, antigo, novo in candidatos:
        if antigo not in mapa and novo not in mapa.values():
            mapa[antigo] = novo

    pares: list[tuple[Saida, Saida]] = []
    for antigo, novo in mapa.items():
        for dh in sorted(rem[antigo].keys() & add[novo].keys()):
            casados, _, _ = _casar_por_nota(rem[antigo][dh], add[novo][dh])
            pares += casados
    return pares


def _nomes_das_notas(notas) -> str:
    return ", ".join(f"'{n}'" if n else "sem nota" for n in sorted(notas, key=lambda n: n or ""))


def _planejar(existing, new_horarios: list[HorarioScrapedData]) -> tuple[DiffStats, list[dict]]:
    """Calcula as mudanças entre a grade gravada e a nova, sem tocar no banco.

    ``existing`` é qualquer coisa com ``dia_semana``, ``observacao``, ``hora`` e
    ``nota`` (o ``Horario`` do banco). Devolve os contadores e os campos de
    cada ``MudancaHorario`` a registrar. É o mesmo cálculo para gravar
    (``compare_and_update_horarios``) e para prever (``contar_mudancas``) —
    a prévia do admin não pode prometer uma coisa e a gravação fazer outra.
    """
    antigas = _saidas_por_chave(
        ((h.dia_semana, h.observacao, formatar_hora(h.hora)), h.nota or None, h) for h in existing
    )
    novas = _saidas_por_chave(
        ((h["dia_semana"], h.get("observacao"), h["hora"]), h.get("nota") or None, h)
        for h in new_horarios
    )

    stats: DiffStats = {"adicoes": 0, "remocoes": 0, "alteracoes": 0}
    registros: list[dict] = []

    # Mesma chave dos dois lados: casa por nota; o que sobra é saída a menos
    # ou a mais naquela hora.
    mesmas: list[tuple[Saida, Saida]] = []
    removidas: list[Saida] = []
    adicionadas: list[Saida] = []
    for chave in sorted(antigas.keys() | novas.keys(), key=str):
        pares, sobra_antiga, sobra_nova = _casar_por_nota(
            antigas.get(chave, []), novas.get(chave, [])
        )
        mesmas += pares
        removidas += sobra_antiga
        adicionadas += sobra_nova

    renomeacoes = _achar_renomeacoes(
        removidas,
        adicionadas,
        antigos={k[1] for k in antigas},
        novos={k[1] for k in novas},
    )
    renomeadas = {id(s) for par in renomeacoes for s in par}
    removidas = [s for s in removidas if id(s) not in renomeadas]
    adicionadas = [s for s in adicionadas if id(s) not in renomeadas]

    # Pareamento de hora mudada: só dentro do mesmo dia e do mesmo sentido.
    rem_por_grupo: dict[tuple[int, str | None], list[str]] = defaultdict(list)
    add_por_grupo: dict[tuple[int, str | None], list[str]] = defaultdict(list)
    notas_removidas: dict[Chave, set[str | None]] = defaultdict(set)
    for (dia, sentido, hora), nota, _ in removidas:
        rem_por_grupo[(dia, sentido)].append(hora)
        notas_removidas[(dia, sentido, hora)].add(nota)
    for (dia, sentido, hora), _, _ in adicionadas:
        add_por_grupo[(dia, sentido)].append(hora)

    # (hora_anterior, hora_nova) / hora → sentido → dias
    change_groups: dict[tuple[str, str], dict[str | None, list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )
    removal_groups: dict[str, dict[str | None, list[int]]] = defaultdict(lambda: defaultdict(list))
    # Saída removida numa hora que continua com outras saídas (uma das três
    # 06:20): para quem pega o ônibus a hora não acabou. Vai para o admin, não
    # para o "Mudou recentemente".
    parciais: dict[str, dict[str | None, list[int]]] = defaultdict(lambda: defaultdict(list))
    addition_groups: dict[str, dict[str | None, list[int]]] = defaultdict(lambda: defaultdict(list))

    for dia, sentido in sorted(rem_por_grupo.keys() | add_por_grupo.keys(), key=str):
        paired, unp_rem, unp_add = _parear_por_dia(
            rem_por_grupo.get((dia, sentido), []),
            add_por_grupo.get((dia, sentido), []),
        )
        for old_h, new_h in paired:
            change_groups[(old_h, new_h)][sentido].append(dia)
        for hora in unp_rem:
            destino = parciais if novas.get((dia, sentido, hora)) else removal_groups
            destino[hora][sentido].append(dia)
        for hora in unp_add:
            addition_groups[hora][sentido].append(dia)

    for (old_hora, new_hora), por_sentido in change_groups.items():
        stats["alteracoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            registros.append(
                _registro(
                    MudancaHorario.TIPO_ALTERACAO_HORARIO,
                    dias,
                    f"Horário alterado: {old_hora} → {new_hora} {quando}",
                    hora_anterior=old_hora,
                    hora_nova=new_hora,
                    sentidos=sentidos,
                )
            )

    for hora, por_sentido in removal_groups.items():
        stats["remocoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            registros.append(
                _registro(
                    MudancaHorario.TIPO_REMOCAO,
                    dias,
                    f"Horário removido: {hora} {quando}",
                    hora_anterior=hora,
                    sentidos=sentidos,
                )
            )

    for hora, por_sentido in parciais.items():
        stats["remocoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            notas = {
                nota
                for sentido in (sentidos or [None])
                for dia in dias
                for nota in notas_removidas.get((dia, sentido or None, hora), ())
            }
            registros.append(
                _registro(
                    MudancaHorario.TIPO_ALTERACAO,
                    dias,
                    f"Saída removida: {hora} {quando}, nota {_nomes_das_notas(notas)}; "
                    f"outras saídas das {hora} continuam",
                    hora_anterior=hora,
                    sentidos=sentidos,
                )
            )

    for hora, por_sentido in addition_groups.items():
        stats["adicoes"] += sum(len(d) for d in por_sentido.values())
        for dias, sentidos in _sentidos_por_dias(por_sentido):
            quando = _descrever_quando(dias, sentidos)
            registros.append(
                _registro(
                    MudancaHorario.TIPO_ADICAO,
                    dias,
                    f"Novo horário: {hora} {quando}",
                    hora_nova=hora,
                    sentidos=sentidos,
                )
            )

    # Mesma saída com rótulo de sentido renomeado e/ou nota diferente.
    def ordem(par: tuple[Saida, Saida]) -> tuple:
        (chave_antiga, nota_antiga, _), (chave_nova, nota_nova, _) = par
        return (str(chave_antiga), str(chave_nova), nota_antiga or "", nota_nova or "")

    for (chave_antiga, nota_antiga, _), (chave_nova, nota_nova, _) in sorted(
        renomeacoes + mesmas, key=ordem
    ):
        obs_changed = chave_antiga[1] != chave_nova[1]
        nota_changed = nota_antiga != nota_nova

        if obs_changed or nota_changed:
            stats["alteracoes"] += 1
            detalhes_parts = []
            if obs_changed:
                detalhes_parts.append(
                    f"Observação alterada de '{chave_antiga[1]}' para '{chave_nova[1]}'"
                )
            if nota_changed:
                detalhes_parts.append(f"Nota alterada de '{nota_antiga}' para '{nota_nova}'")
            registro = _registro(
                MudancaHorario.TIPO_ALTERACAO,
                [chave_antiga[0]],
                " | ".join(detalhes_parts),
                hora_anterior=chave_antiga[2],
                hora_nova=chave_nova[2],
            )
            registro["dias"] = None
            registros.append(registro)

    return stats, registros


def contar_mudancas(existing, new_horarios: list[HorarioScrapedData]) -> DiffStats:
    """Os contadores que ``compare_and_update_horarios`` devolveria, sem gravar nada.

    É o que a prévia da importação no admin mostra antes de confirmar.
    """
    return _planejar(existing, new_horarios)[0]


async def compare_and_update_horarios(
    db: AsyncSession, rota_id: int, new_horarios: list[HorarioScrapedData]
) -> DiffStats:
    """Compara horários novos com os existentes, registra as mudanças e grava a grade nova."""
    logger = get_context_logger(rota_id=rota_id, operation="diff")

    query = select(Horario).where(Horario.rota_id == rota_id)
    result = await db.execute(query)
    existing = result.scalars().all()

    stats, registros = _planejar(existing, new_horarios)
    agora = utcnow()
    for registro in registros:
        db.add(MudancaHorario(rota_id=rota_id, data=agora, **registro))
        logger.info(registro["detalhes"])

    # A grade gravada tem que ser exatamente a raspada. A decisão de regravar
    # olha o conteúdo inteiro, não os contadores acima: se o registro de
    # mudanças deixar passar algum caso, o dado publicado continua certo.
    conteudo_antigo = Counter(
        (h.dia_semana, h.observacao, formatar_hora(h.hora), h.nota) for h in existing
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
