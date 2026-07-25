"""Testes de app/utils/estatico.py — imagem referenciada no banco que sumiu do disco.

A rotação de uploads apaga o arquivo e não mexe na coluna (`Recado.imagem_path`,
as fotos de `animais_adocao`), então o template precisa checar antes de emitir o
`<img>`, senão o painel mostra o ícone de imagem quebrada.
"""

from __future__ import annotations

import pytest

from app.utils import estatico
from app.utils.estatico import estatico_existe, filtrar_estaticos


@pytest.fixture
def static_dir(tmp_path, monkeypatch):
    """Aponta a raiz de static/ para um diretório temporário."""
    monkeypatch.setattr(estatico, "_STATIC_DIR", tmp_path)
    (tmp_path / "uploads" / "recados").mkdir(parents=True)
    return tmp_path


def test_existe_so_quando_o_arquivo_esta_no_disco(static_dir):
    (static_dir / "uploads" / "recados" / "foto.jpg").write_bytes(b"x")

    assert estatico_existe("uploads/recados/foto.jpg")
    assert not estatico_existe("uploads/recados/apagada.jpg")


def test_valores_vazios_ou_estranhos_nao_explodem(static_dir):
    assert not estatico_existe(None)
    assert not estatico_existe("")
    assert not estatico_existe(123)  # coluna corrompida não pode virar 500


def test_diretorio_nao_conta_como_arquivo(static_dir):
    assert not estatico_existe("uploads/recados")


def test_nao_sai_de_static(static_dir, tmp_path):
    """Caminho com .. ou absoluto é recusado, mesmo que o arquivo exista."""
    fora = tmp_path.parent / "fora.jpg"
    fora.write_bytes(b"x")

    assert not estatico_existe(f"../{fora.name}")
    assert not estatico_existe(str(fora))


def test_filtrar_preserva_ordem_e_descarta_o_que_sumiu(static_dir):
    base = static_dir / "uploads" / "recados"
    (base / "a.webp").write_bytes(b"x")
    (base / "c.webp").write_bytes(b"x")

    fotos = ["uploads/recados/a.webp", "uploads/recados/b.webp", "uploads/recados/c.webp"]

    assert filtrar_estaticos(fotos) == ["uploads/recados/a.webp", "uploads/recados/c.webp"]


def test_filtrar_aceita_none_e_lista_vazia(static_dir):
    assert filtrar_estaticos(None) == []
    assert filtrar_estaticos([]) == []


def test_globals_registrados_nos_dois_ambientes_jinja():
    """Os templates chamam pelo nome; renomear sem atualizar aqui quebraria em silêncio.

    A página de adoção só executa `filtrar_estaticos` quando há animal cadastrado,
    então em ambiente sem dados um nome errado passaria despercebido.
    """
    from app.routers.admin.dependencias import templates as templates_admin
    from app.routers.pages import templates as templates_publico

    for env in (templates_publico.env, templates_admin.env):
        assert env.globals["estatico_existe"] is estatico_existe
        assert env.globals["filtrar_estaticos"] is filtrar_estaticos
