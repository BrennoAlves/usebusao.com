"""Testes unitários do DiffService."""

from __future__ import annotations

from datetime import time

import pytest
from sqlalchemy import func, select

from app.models import Horario, MudancaHorario
from app.services.diff import _formatar_dias, _parear_por_dia, compare_and_update_horarios
from tests.factories import make_empresa, make_horario, make_rota

# ── Helper functions (pure unit tests, no DB) ──


class TestFormatarDias:
    def test_single_weekday(self):
        assert _formatar_dias([0]) == "Segunda-feira"

    def test_single_saturday(self):
        assert _formatar_dias([5]) == "Sabado"

    def test_single_sunday(self):
        assert _formatar_dias([6]) == "Domingo"

    def test_seg_a_sex(self):
        assert _formatar_dias([0, 1, 2, 3, 4]) == "Seg a Sex"

    def test_seg_a_qui(self):
        assert _formatar_dias([0, 1, 2, 3]) == "Seg a Qui"

    def test_seg_a_sab(self):
        assert _formatar_dias([0, 1, 2, 3, 4, 5]) == "Seg a Sáb"

    def test_sab_e_dom(self):
        assert _formatar_dias([5, 6]) == "Sáb a Dom"

    def test_non_consecutive(self):
        assert _formatar_dias([0, 2, 4]) == "Seg, Qua e Sex"

    def test_two_consecutive(self):
        assert _formatar_dias([0, 1]) == "Seg a Ter"

    def test_all_days(self):
        assert _formatar_dias([0, 1, 2, 3, 4, 5, 6]) == "Seg a Dom"

    def test_empty(self):
        assert _formatar_dias([]) == ""

    def test_unsorted_input(self):
        assert _formatar_dias([4, 2, 0, 1, 3]) == "Seg a Sex"


class TestParearPorDia:
    def test_simple_pairing(self):
        paired, unp_rem, unp_add = _parear_por_dia(["12:05"], ["12:25"])
        assert paired == [("12:05", "12:25")]
        assert unp_rem == []
        assert unp_add == []

    def test_too_far_apart(self):
        paired, unp_rem, unp_add = _parear_por_dia(["06:00"], ["22:00"])
        assert paired == []
        assert unp_rem == ["06:00"]
        assert unp_add == ["22:00"]

    def test_boundary_60min(self):
        paired, unp_rem, unp_add = _parear_por_dia(["12:00"], ["13:00"])
        assert paired == [("12:00", "13:00")]
        assert unp_rem == []
        assert unp_add == []

    def test_over_threshold(self):
        paired, unp_rem, unp_add = _parear_por_dia(["12:00"], ["13:01"])
        assert paired == []
        assert unp_rem == ["12:00"]
        assert unp_add == ["13:01"]

    def test_multiple_pairings(self):
        paired, unp_rem, unp_add = _parear_por_dia(
            ["06:00", "12:05", "18:00"],
            ["06:15", "12:25", "18:30"],
        )
        assert len(paired) == 3
        assert ("06:00", "06:15") in paired
        assert ("12:05", "12:25") in paired
        assert ("18:00", "18:30") in paired

    def test_mixed_paired_and_unpaired(self):
        paired, unp_rem, unp_add = _parear_por_dia(
            ["06:00", "18:00"],
            ["06:15", "22:00"],
        )
        assert paired == [("06:00", "06:15")]
        assert unp_rem == ["18:00"]
        assert unp_add == ["22:00"]

    def test_empty_removals(self):
        paired, unp_rem, unp_add = _parear_por_dia([], ["08:00"])
        assert paired == []
        assert unp_rem == []
        assert unp_add == ["08:00"]

    def test_empty_additions(self):
        paired, unp_rem, unp_add = _parear_por_dia(["08:00"], [])
        assert paired == []
        assert unp_rem == ["08:00"]
        assert unp_add == []

    def test_both_empty(self):
        paired, unp_rem, unp_add = _parear_por_dia([], [])
        assert paired == []
        assert unp_rem == []
        assert unp_add == []


# ── Integration tests (with DB) ──


@pytest.mark.asyncio
async def test_compare_and_update_horarios_detecta_adicao(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Diff A", slug="empresa-diff-a")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="501", nome="Linha A")
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 0), observacao="Saída Centro"
    )

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [
            {"dia_semana": 0, "hora": "06:00", "observacao": "Saída Centro"},
            {"dia_semana": 0, "hora": "06:30", "observacao": "Saída Centro"},
        ],
    )
    await db_session.commit()

    assert stats["adicoes"] == 1
    assert stats["remocoes"] == 0
    assert stats["alteracoes"] == 0

    mudancas = (
        (await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert any(m.tipo == MudancaHorario.TIPO_ADICAO for m in mudancas)


@pytest.mark.asyncio
async def test_compare_and_update_horarios_detecta_remocao(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Diff B", slug="empresa-diff-b")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="502", nome="Linha B")
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 0), observacao="Saída Centro"
    )
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=0, hora=time(7, 0), observacao="Saída Centro"
    )

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [{"dia_semana": 0, "hora": "06:00", "observacao": "Saída Centro"}],
    )
    await db_session.commit()

    assert stats["adicoes"] == 0
    assert stats["remocoes"] == 1
    assert stats["alteracoes"] == 0

    horarios_count = (
        await db_session.execute(select(func.count(Horario.id)).where(Horario.rota_id == rota.id))
    ).scalar_one()
    assert horarios_count == 1


@pytest.mark.asyncio
async def test_compare_and_update_horarios_detecta_alteracao_em_obs_ou_nota(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Diff C", slug="empresa-diff-c")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="503", nome="Linha C")
    await make_horario(
        db_session,
        rota_id=rota.id,
        dia_semana=0,
        hora=time(8, 0),
        observacao="Saída Centro",
        nota="PR",
    )

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [{"dia_semana": 0, "hora": "08:00", "observacao": "Saída Bairro", "nota": "VF"}],
    )
    await db_session.commit()

    assert stats["adicoes"] == 0
    assert stats["remocoes"] == 0
    assert stats["alteracoes"] == 1

    mudanca = (
        await db_session.execute(
            select(MudancaHorario).where(
                MudancaHorario.rota_id == rota.id,
                MudancaHorario.tipo == MudancaHorario.TIPO_ALTERACAO,
            )
        )
    ).scalar_one()
    assert "Observação alterada" in (mudanca.detalhes or "")
    assert "Nota alterada" in (mudanca.detalhes or "")


@pytest.mark.asyncio
async def test_time_change_paired_single_day(db_session):
    """Quando um horário muda num só dia, deve gerar 1 registro alteracao_horario."""
    empresa = await make_empresa(db_session, nome="Empresa Pair", slug="empresa-pair")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="510", nome="Pareamento")
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(12, 5))

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [{"dia_semana": 0, "hora": "12:25"}],
    )
    await db_session.commit()

    # Pareado: 1 remoção + 1 adição = 1 alteração
    assert stats["alteracoes"] == 1
    assert stats["adicoes"] == 0
    assert stats["remocoes"] == 0

    mudancas = (
        (await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert len(mudancas) == 1
    m = mudancas[0]
    assert m.tipo == MudancaHorario.TIPO_ALTERACAO_HORARIO
    assert m.hora_anterior == "12:05"
    assert m.hora_nova == "12:25"
    assert m.dia_semana == 0
    assert "12:05" in m.detalhes
    assert "12:25" in m.detalhes


@pytest.mark.asyncio
async def test_time_change_grouped_weekdays(db_session):
    """Quando o mesmo horário muda em todos os dias úteis, gera 1 registro agrupado."""
    empresa = await make_empresa(db_session, nome="Empresa Group", slug="empresa-group")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="511", nome="Agrupamento")

    # Criar horário 12:05 para seg-sex (dias 0-4)
    for dia in range(5):
        await make_horario(db_session, rota_id=rota.id, dia_semana=dia, hora=time(12, 5))

    new_horarios = [{"dia_semana": dia, "hora": "12:25"} for dia in range(5)]
    stats = await compare_and_update_horarios(db_session, rota.id, new_horarios)
    await db_session.commit()

    # 5 dias alterados, mas 1 único registro agrupado
    assert stats["alteracoes"] == 5

    mudancas = (
        (await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert len(mudancas) == 1
    m = mudancas[0]
    assert m.tipo == MudancaHorario.TIPO_ALTERACAO_HORARIO
    assert m.hora_anterior == "12:05"
    assert m.hora_nova == "12:25"
    assert m.dia_semana is None  # Agrupado
    assert "Seg a Sex" in m.detalhes


@pytest.mark.asyncio
async def test_time_change_seg_qui_plus_sex_different(db_session):
    """Seg-Qui muda de 12:05→12:25, Sex muda de 12:05→12:40: 2 registros."""
    empresa = await make_empresa(db_session, nome="Empresa Split", slug="empresa-split")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="512", nome="Split")

    for dia in range(5):
        await make_horario(db_session, rota_id=rota.id, dia_semana=dia, hora=time(12, 5))

    new_horarios = [{"dia_semana": dia, "hora": "12:25"} for dia in range(4)]
    new_horarios.append({"dia_semana": 4, "hora": "12:40"})
    stats = await compare_and_update_horarios(db_session, rota.id, new_horarios)
    await db_session.commit()

    assert stats["alteracoes"] == 5

    mudancas = (
        (
            await db_session.execute(
                select(MudancaHorario)
                .where(MudancaHorario.rota_id == rota.id)
                .order_by(MudancaHorario.hora_nova)
            )
        )
        .scalars()
        .all()
    )
    assert len(mudancas) == 2

    # 12:05 → 12:25 (Seg a Qui)
    m1 = next(m for m in mudancas if m.hora_nova == "12:25")
    assert m1.tipo == MudancaHorario.TIPO_ALTERACAO_HORARIO
    assert m1.dia_semana is None
    assert "Seg a Qui" in m1.detalhes

    # 12:05 → 12:40 (Sexta-feira)
    m2 = next(m for m in mudancas if m.hora_nova == "12:40")
    assert m2.tipo == MudancaHorario.TIPO_ALTERACAO_HORARIO
    assert m2.dia_semana == 4
    assert "Sexta-feira" in m2.detalhes


@pytest.mark.asyncio
async def test_pure_addition_grouped(db_session):
    """Adição pura (sem remoção correspondente) agrupada em dias úteis."""
    empresa = await make_empresa(db_session, nome="Empresa Add", slug="empresa-add")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="513", nome="Add")

    new_horarios = [{"dia_semana": dia, "hora": "14:30"} for dia in range(5)]
    stats = await compare_and_update_horarios(db_session, rota.id, new_horarios)
    await db_session.commit()

    assert stats["adicoes"] == 5

    mudancas = (
        (await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert len(mudancas) == 1
    m = mudancas[0]
    assert m.tipo == MudancaHorario.TIPO_ADICAO
    assert m.hora_nova == "14:30"
    assert "Seg a Sex" in m.detalhes


@pytest.mark.asyncio
async def test_pure_removal_grouped(db_session):
    """Remoção pura (sem adição correspondente) agrupada."""
    empresa = await make_empresa(db_session, nome="Empresa Rem", slug="empresa-rem")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="514", nome="Rem")

    for dia in range(5):
        await make_horario(db_session, rota_id=rota.id, dia_semana=dia, hora=time(8, 0))

    stats = await compare_and_update_horarios(db_session, rota.id, [])
    await db_session.commit()

    assert stats["remocoes"] == 5

    mudancas = (
        (await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert len(mudancas) == 1
    m = mudancas[0]
    assert m.tipo == MudancaHorario.TIPO_REMOCAO
    assert m.hora_anterior == "08:00"
    assert "Seg a Sex" in m.detalhes


@pytest.mark.asyncio
async def test_mixed_changes_additions_and_removals(db_session):
    """Mix: mudança de horário + adição pura + remoção pura."""
    empresa = await make_empresa(db_session, nome="Empresa Mix", slug="empresa-mix")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="515", nome="Mix")

    # Existente: 06:00 e 12:05 na segunda
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 0))
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(12, 5))

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [
            {"dia_semana": 0, "hora": "12:25"},  # 12:05→12:25 (pareado)
            {"dia_semana": 0, "hora": "22:00"},  # adição pura (longe de 06:00)
        ],
    )
    await db_session.commit()

    # 12:05→12:25 pareado como alteração, 06:00 removido, 22:00 adicionado
    assert stats["alteracoes"] == 1
    assert stats["remocoes"] == 1
    assert stats["adicoes"] == 1

    mudancas = (
        (
            await db_session.execute(
                select(MudancaHorario)
                .where(MudancaHorario.rota_id == rota.id)
                .order_by(MudancaHorario.tipo)
            )
        )
        .scalars()
        .all()
    )
    assert len(mudancas) == 3

    tipos = {m.tipo for m in mudancas}
    assert MudancaHorario.TIPO_ADICAO in tipos
    assert MudancaHorario.TIPO_REMOCAO in tipos
    assert MudancaHorario.TIPO_ALTERACAO_HORARIO in tipos


# ── Mesma hora nos dois sentidos ──
#
# Regressão: o diff indexava por (dia, hora) sem o sentido. Numa linha em que
# 06:10 sai das duas pontas, as duas linhas do banco caíam na mesma chave e a
# mudança num lado só passava em branco — dependendo da ordem das linhas, a
# saída removida continuava publicada e a grade nunca era regravada.


async def _grade(db, rota_id):
    linhas = (await db.execute(select(Horario).where(Horario.rota_id == rota_id))).scalars()
    return sorted((h.dia_semana, h.hora.strftime("%H:%M"), h.observacao) for h in linhas)


@pytest.mark.asyncio
@pytest.mark.parametrize("ordem", [("Saída de A", "Saída de B"), ("Saída de B", "Saída de A")])
async def test_saida_removida_de_um_sentido_so(db_session, ordem):
    empresa = await make_empresa(
        db_session, nome=f"Dois Lados {ordem[0]}", slug=f"dl-{ordem[0][-1]}"
    )
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="520", nome="Dois lados")
    for sentido in ordem:
        await make_horario(
            db_session, rota_id=rota.id, dia_semana=6, hora=time(6, 10), observacao=sentido
        )

    stats = await compare_and_update_horarios(
        db_session, rota.id, [{"dia_semana": 6, "hora": "06:10", "observacao": "Saída de A"}]
    )
    await db_session.commit()

    assert await _grade(db_session, rota.id) == [(6, "06:10", "Saída de A")]
    assert stats["remocoes"] == 1
    m = (
        await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id))
    ).scalar_one()
    assert m.tipo == MudancaHorario.TIPO_REMOCAO
    assert "Saída de B" in m.detalhes


@pytest.mark.asyncio
async def test_saida_adicionada_no_outro_sentido(db_session):
    empresa = await make_empresa(db_session, nome="Dois Lados Add", slug="dl-add")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="521", nome="Dois lados")
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=6, hora=time(17, 25), observacao="Saída de A"
    )

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [
            {"dia_semana": 6, "hora": "17:25", "observacao": "Saída de A"},
            {"dia_semana": 6, "hora": "17:25", "observacao": "Saída de B"},
        ],
    )
    await db_session.commit()

    assert await _grade(db_session, rota.id) == [
        (6, "17:25", "Saída de A"),
        (6, "17:25", "Saída de B"),
    ]
    assert stats["adicoes"] == 1


@pytest.mark.asyncio
async def test_hora_mudada_nas_duas_pontas_gera_um_registro(db_session):
    """A mesma mudança nos dois sentidos é uma frase só no "Mudou recentemente"."""
    empresa = await make_empresa(db_session, nome="Dois Lados Alt", slug="dl-alt")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="522", nome="Dois lados")
    for sentido in ("Saída de A", "Saída de B"):
        await make_horario(
            db_session, rota_id=rota.id, dia_semana=6, hora=time(6, 10), observacao=sentido
        )

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [
            {"dia_semana": 6, "hora": "06:20", "observacao": "Saída de A"},
            {"dia_semana": 6, "hora": "06:20", "observacao": "Saída de B"},
        ],
    )
    await db_session.commit()

    assert stats["alteracoes"] == 2
    m = (
        await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id))
    ).scalar_one()
    assert (m.hora_anterior, m.hora_nova) == ("06:10", "06:20")
    assert "Saída de A, Saída de B" in m.detalhes


@pytest.mark.asyncio
async def test_hora_nao_pareia_com_a_do_outro_sentido(db_session):
    """06:10 que sai de A e 06:25 que entra em B não são "06:10 virou 06:25"."""
    empresa = await make_empresa(db_session, nome="Dois Lados Par", slug="dl-par")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="523", nome="Dois lados")
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=0, hora=time(7, 0), observacao="Saída de A"
    )
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=0, hora=time(7, 0), observacao="Saída de B"
    )
    await make_horario(
        db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 10), observacao="Saída de A"
    )

    stats = await compare_and_update_horarios(
        db_session,
        rota.id,
        [
            {"dia_semana": 0, "hora": "07:00", "observacao": "Saída de A"},
            {"dia_semana": 0, "hora": "07:00", "observacao": "Saída de B"},
            {"dia_semana": 0, "hora": "06:25", "observacao": "Saída de B"},
        ],
    )
    await db_session.commit()

    assert stats == {"adicoes": 1, "remocoes": 1, "alteracoes": 0}


@pytest.mark.asyncio
async def test_grade_regravada_mesmo_sem_mudanca_registravel(db_session):
    """Linha duplicada no banco some na regravação, mesmo sem mudança de horário."""
    empresa = await make_empresa(db_session, nome="Dois Lados Dup", slug="dl-dup")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="524", nome="Dois lados")
    for _ in range(2):
        await make_horario(
            db_session, rota_id=rota.id, dia_semana=1, hora=time(9, 0), observacao="Saída de A"
        )

    stats = await compare_and_update_horarios(
        db_session, rota.id, [{"dia_semana": 1, "hora": "09:00", "observacao": "Saída de A"}]
    )
    await db_session.commit()

    assert stats == {"adicoes": 0, "remocoes": 0, "alteracoes": 0}
    assert await _grade(db_session, rota.id) == [(1, "09:00", "Saída de A")]
