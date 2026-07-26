"""Testes unitários do script safe_pull_deploy."""

from __future__ import annotations

import pytest

from scripts.ops import safe_pull_deploy as spd
from scripts.ops.safe_pull_deploy import (
    DeployError,
    build_smoke_urls,
)


def test_build_smoke_urls_gera_health_home_login():
    urls = build_smoke_urls("http://127.0.0.1:8000/health")
    assert urls[0] == "http://127.0.0.1:8000/health"
    assert "http://127.0.0.1:8000/" in urls
    assert "http://127.0.0.1:8000/adoado/login" in urls


def test_build_smoke_urls_rejeita_url_invalida():
    with pytest.raises(DeployError):
        build_smoke_urls("127.0.0.1:8000/health")


# --- Sync de dependências -----------------------------------------------------
#
# O deploy passava verde deixando o venv na versão anterior: o uv.lock chegava
# certo pelo pull e ninguém instalava. Foi assim que uma atualização do pillow
# fechando CVEs não chegou em produção.


def test_resolver_uv_prefere_o_path(monkeypatch):
    monkeypatch.setattr(spd.shutil, "which", lambda _: "/usr/bin/uv")
    assert spd.resolver_uv() == "/usr/bin/uv"


def test_resolver_uv_acha_no_home_quando_fora_do_path(tmp_path, monkeypatch):
    """SSH não-interativo não carrega o perfil, então ~/.local/bin fica de fora."""
    monkeypatch.setattr(spd.shutil, "which", lambda _: None)
    monkeypatch.setattr(spd.Path, "home", classmethod(lambda cls: tmp_path))
    uv = tmp_path / ".local" / "bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text("#!/bin/sh\n")

    assert spd.resolver_uv() == str(uv)


def test_resolver_uv_falha_explicito_quando_nao_existe(tmp_path, monkeypatch):
    """Falhar aqui aborta o deploy e dispara o rollback — melhor que seguir."""
    monkeypatch.setattr(spd.shutil, "which", lambda _: None)
    monkeypatch.setattr(spd.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(spd.Path, "is_file", lambda self: False)

    with pytest.raises(DeployError, match="uv não encontrado"):
        spd.resolver_uv()


def test_sync_usa_frozen_para_nao_mexer_no_lock(monkeypatch, tmp_path):
    """`--frozen` instala exatamente o lock; sem ele o deploy poderia resolvê-lo."""
    chamadas = []
    monkeypatch.setattr(spd, "resolver_uv", lambda: "/bin/uv")
    monkeypatch.setattr(spd, "run_cmd", lambda cmd, cwd=None: chamadas.append((cmd, cwd)))

    spd.sync_dependencias(tmp_path)

    assert chamadas == [(["/bin/uv", "sync", "--frozen"], tmp_path)]
