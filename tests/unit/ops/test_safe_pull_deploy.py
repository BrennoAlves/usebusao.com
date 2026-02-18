"""Testes unitários do script safe_pull_deploy."""
from __future__ import annotations

import pytest

from scripts.ops.safe_pull_deploy import (
    CheckStatus,
    DeployError,
    build_smoke_urls,
    parse_required_checks,
    validate_remote_checks,
)


def test_parse_required_checks_aceita_csv_e_repetidos():
    checks = parse_required_checks(["tests-unit-integration,quality-smoke", "quality-smoke", "  "])
    assert checks == ["tests-unit-integration", "quality-smoke"]


def test_build_smoke_urls_gera_health_home_login():
    urls = build_smoke_urls("http://127.0.0.1:8000/health")
    assert urls[0] == "http://127.0.0.1:8000/health"
    assert "http://127.0.0.1:8000/" in urls
    assert "http://127.0.0.1:8000/adoado/login" in urls


def test_build_smoke_urls_rejeita_url_invalida():
    with pytest.raises(DeployError):
        build_smoke_urls("127.0.0.1:8000/health")


def test_validate_remote_checks_required_green(monkeypatch):
    def fake_read_json_url(url: str, headers: dict[str, str]):
        if "check-runs" in url:
            return {
                "check_runs": [
                    {"name": "tests-unit-integration", "status": "completed", "conclusion": "success"},
                    {"name": "quality-smoke", "status": "completed", "conclusion": "success"},
                ]
            }
        return {"state": "success"}

    monkeypatch.setattr("scripts.ops.safe_pull_deploy.read_json_url", fake_read_json_url)
    status = validate_remote_checks(
        repo="BrennoAlves/horariobus",
        sha="abc123",
        required_checks=["tests-unit-integration", "quality-smoke"],
        github_token=None,
    )
    assert isinstance(status, CheckStatus)
    assert status.ok is True


def test_validate_remote_checks_required_missing(monkeypatch):
    def fake_read_json_url(url: str, headers: dict[str, str]):
        if "check-runs" in url:
            return {"check_runs": [{"name": "quality-smoke", "status": "completed", "conclusion": "success"}]}
        return {"state": "success"}

    monkeypatch.setattr("scripts.ops.safe_pull_deploy.read_json_url", fake_read_json_url)
    status = validate_remote_checks(
        repo="BrennoAlves/horariobus",
        sha="abc123",
        required_checks=["tests-unit-integration"],
        github_token=None,
    )
    assert status.ok is False
    assert "ausentes" in status.reason
