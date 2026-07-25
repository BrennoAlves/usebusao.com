"""Testes da rotação da pasta de uploads do contato (_rotacionar_uploads).

O gatilho é o tamanho da pasta, não a idade nem a contagem: a maioria dos recados
não tem imagem, então a pasta quase não cresce e um teto por dias/quantidade só
apagaria anexo de recado legítimo à toa. O que importa é o disco da VM.

Regressão que originou o arquivo: a listagem usava ``glob(...) | glob(...)``, que
levanta TypeError (gerador não suporta ``|``). O ``except`` cego engolia o erro e
a rotação nunca rodava.
"""

from __future__ import annotations

import os
import time

import pytest

from app.routers import pages


@pytest.fixture
def uploads(tmp_path):
    """Pasta temporária passada direto para a rotação (ela recebe a pasta)."""
    return tmp_path


def _criar(diretorio, nome: str, tamanho: int = 1024, dias_atras: float = 0):
    """Cria um arquivo com N bytes e mtime deslocado N dias para o passado."""
    caminho = diretorio / nome
    caminho.write_bytes(b"x" * tamanho)
    quando = time.time() - dias_atras * 86400
    os.utime(caminho, (quando, quando))
    return caminho


def _teto(monkeypatch, teto: int, alvo: int):
    monkeypatch.setattr(pages, "_UPLOADS_TETO_BYTES", teto)
    monkeypatch.setattr(pages, "_UPLOADS_ALVO_BYTES", alvo)


def test_abaixo_do_teto_nao_apaga_nada_mesmo_sendo_antigo(uploads, monkeypatch):
    """O caso normal: pasta pequena, nada é apagado — nem imagem de anos atrás.

    É a correção de rumo em relação à rotação por idade: anexo de recado legítimo
    não desaparece só por ter envelhecido.
    """
    _teto(monkeypatch, teto=10_000, alvo=5_000)

    # 8.000 B: acima do alvo, abaixo do teto. Essa faixa é de propósito — se o
    # teto deixar de ser respeitado, a rotação limparia até o alvo e este teste
    # falha. Com o total já abaixo do alvo, ele passaria pelo motivo errado.
    antigos = [_criar(uploads, f"img{i}.jpg", tamanho=1000, dias_atras=365 * 3) for i in range(8)]

    pages._rotacionar_uploads(uploads)

    assert all(f.exists() for f in antigos)


def test_acima_do_teto_apaga_os_mais_antigos_ate_o_alvo(uploads, monkeypatch):
    """Estourou: apaga do mais antigo para o mais novo até chegar no alvo."""
    _teto(monkeypatch, teto=10_000, alvo=5_000)

    # 10 arquivos de 1200 B = 12.000 B (acima do teto de 10.000).
    # Precisa apagar até <= 5.000, ou seja, 6 arquivos (sobram 4 × 1200 = 4.800).
    arquivos = [_criar(uploads, f"img{i}.jpg", tamanho=1200, dias_atras=10 - i) for i in range(10)]

    pages._rotacionar_uploads(uploads)

    vivos = [f.name for f in arquivos if f.exists()]
    assert vivos == ["img6.jpg", "img7.jpg", "img8.jpg", "img9.jpg"]
    assert sum(f.stat().st_size for f in arquivos if f.exists()) <= 5_000


def test_para_no_alvo_e_nao_esvazia_a_pasta(uploads, monkeypatch):
    """Rotação assertiva, não terra arrasada: para assim que chega no alvo."""
    _teto(monkeypatch, teto=1_000, alvo=900)

    arquivos = [_criar(uploads, f"img{i}.jpg", tamanho=100, dias_atras=20 - i) for i in range(11)]

    pages._rotacionar_uploads(uploads)

    # 1100 B > teto 1000; apaga só o mais antigo para cair em 1000... ainda > 900,
    # então apaga mais um: sobram 9 arquivos (900 B).
    assert len([f for f in arquivos if f.exists()]) == 9
    assert not arquivos[0].exists(), "o mais antigo cai primeiro"
    assert arquivos[-1].exists(), "o mais novo nunca é o primeiro a cair"


def test_so_as_tres_extensoes_de_imagem_entram_na_rotacao(uploads, monkeypatch):
    """Um .txt na pasta não conta para o total nem é apagado."""
    _teto(monkeypatch, teto=1_000, alvo=500)

    outro_tipo = _criar(uploads, "nao_e_imagem.txt", tamanho=5_000, dias_atras=365)
    imagem = _criar(uploads, "img.jpg", tamanho=100, dias_atras=1)

    pages._rotacionar_uploads(uploads)

    assert outro_tipo.exists(), "o .txt não entra na conta e sobrevive"
    assert imagem.exists(), "sozinha a imagem está muito abaixo do teto"


def test_falha_na_listagem_e_logada_sem_propagar(uploads, monkeypatch, caplog):
    """Erro ao listar não explode para o chamador (upload de contato), mas loga."""

    def _explode(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(uploads.__class__, "glob", _explode)

    with caplog.at_level("ERROR"):
        pages._rotacionar_uploads(uploads)

    assert "rotação" in caplog.text.lower()
