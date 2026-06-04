"""Testes unitários do script safe_pull_deploy."""

from __future__ import annotations

import pytest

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
