"""Chave canônica de nomes de lugar, compartilhada por scraper e corredores."""

import pytest

from app.scrapers import edilson
from app.services import corredores, diff, quadro_horarios
from app.utils.texto import chave_canonica


@pytest.mark.parametrize(
    "grafia",
    ["SÃO JOÃO DEL REI", "São João Del Rei", "São João del-Rei", "  sao joao del rei  "],
)
def test_grafias_da_mesma_cidade_colapsam(grafia):
    assert chave_canonica(grafia) == "sao-joao-del-rei"


def test_nome_vazio_vira_chave_vazia():
    assert chave_canonica(None) == ""
    assert chave_canonica("") == ""


def test_scraper_e_corredores_usam_a_mesma_chave():
    """Eram duas cópias da mesma função; uma divergir da outra quebrava o casamento de sentidos."""
    assert edilson.chave_canonica is chave_canonica
    assert corredores.chave_canonica is chave_canonica


def test_diff_formata_hora_como_o_quadro():
    assert diff.formatar_hora is quadro_horarios.formatar_hora
