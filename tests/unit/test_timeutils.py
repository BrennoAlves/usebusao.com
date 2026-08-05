"""Testes da conversão de fuso usada na exibição de datas."""

from datetime import UTC, date, datetime

from app.utils.timeutils import formatar_local


def test_datetime_naive_do_banco_vira_hora_local():
    """UTC naive (como o banco grava) precisa recuar 3h para o fuso da cidade.

    O caso é literal: o erro de scraping gravado às 19:01 UTC aconteceu às
    16:01 em São João del-Rei, e o painel mostrava 19:01.
    """
    gravado = datetime(2026, 2, 3, 19, 1, 13)
    assert formatar_local(gravado, "%d/%m %H:%M") == "03/02 16:01"


def test_conversao_atravessa_a_meia_noite():
    """Instante logo depois da meia-noite UTC cai no dia anterior local."""
    gravado = datetime(2026, 2, 4, 1, 30)
    assert formatar_local(gravado, "%d/%m %H:%M") == "03/02 22:30"


def test_datetime_com_tzinfo_nao_e_deslocado_duas_vezes():
    """Valor que já sabe seu fuso deve ser só convertido, nunca reinterpretado."""
    gravado = datetime(2026, 2, 3, 19, 1, tzinfo=UTC)
    assert formatar_local(gravado, "%H:%M") == "16:01"


def test_date_puro_passa_direto():
    """Data de evento é Date, não tem hora — converter deslocaria o dia à toa."""
    assert formatar_local(date(2026, 2, 3), "%d/%m/%Y") == "03/02/2026"


def test_none_vira_string_vazia_para_o_template_decidir():
    """Coluna nula não pode explodir a página; o fallback é do template."""
    assert formatar_local(None) == ""
