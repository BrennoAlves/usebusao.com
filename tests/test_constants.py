"""Tests for the constants module."""
import pytest

from app.constants import (
    DiaSemana,
    DIAS_SEMANA_NOMES,
    DIAS_SEMANA_MAP,
    get_dia_nome,
    LogStatus,
    MudancaTipo,
)


class TestDiaSemana:
    """Tests for DiaSemana enum."""

    def test_values(self):
        """Test enum values are correct."""
        assert DiaSemana.SEGUNDA == 0
        assert DiaSemana.TERCA == 1
        assert DiaSemana.QUARTA == 2
        assert DiaSemana.QUINTA == 3
        assert DiaSemana.SEXTA == 4
        assert DiaSemana.SABADO == 5
        assert DiaSemana.DOMINGO == 6

    def test_is_int(self):
        """Test enum values are integers."""
        assert isinstance(DiaSemana.SEGUNDA, int)
        assert DiaSemana.SEGUNDA + 1 == 1


class TestDiasSemanaMap:
    """Tests for day name mappings."""

    def test_all_days_have_names(self):
        """Test all days have Portuguese names."""
        for dia in DiaSemana:
            assert dia in DIAS_SEMANA_NOMES
            assert isinstance(DIAS_SEMANA_NOMES[dia], str)

    def test_map_contains_abbreviations(self):
        """Test map contains common abbreviations."""
        assert DIAS_SEMANA_MAP["seg"] == 0
        assert DIAS_SEMANA_MAP["ter"] == 1
        assert DIAS_SEMANA_MAP["qua"] == 2
        assert DIAS_SEMANA_MAP["qui"] == 3
        assert DIAS_SEMANA_MAP["sex"] == 4
        assert DIAS_SEMANA_MAP["sab"] == 5
        assert DIAS_SEMANA_MAP["dom"] == 6


class TestGetDiaNome:
    """Tests for get_dia_nome function."""

    def test_valid_days(self):
        """Test getting names for valid days."""
        assert get_dia_nome(0) == "Segunda-feira"
        assert get_dia_nome(5) == "Sabado"
        assert get_dia_nome(6) == "Domingo"

    def test_invalid_day(self):
        """Test getting name for invalid day returns 'Desconhecido'."""
        assert get_dia_nome(-1) == "Desconhecido"
        assert get_dia_nome(7) == "Desconhecido"
        assert get_dia_nome(100) == "Desconhecido"


class TestLogStatus:
    """Tests for LogStatus enum."""

    def test_values(self):
        """Test enum string values."""
        assert LogStatus.SUCCESS == "success"
        assert LogStatus.ERROR == "error"
        assert LogStatus.WARNING == "warning"

    def test_is_string(self):
        """Test enum values are strings."""
        assert isinstance(LogStatus.SUCCESS, str)


class TestMudancaTipo:
    """Tests for MudancaTipo enum."""

    def test_values(self):
        """Test enum string values."""
        assert MudancaTipo.ADICAO == "adicao"
        assert MudancaTipo.REMOCAO == "remocao"
        assert MudancaTipo.ALTERACAO == "alteracao"

    def test_is_string(self):
        """Test enum values are strings."""
        assert isinstance(MudancaTipo.ADICAO, str)
