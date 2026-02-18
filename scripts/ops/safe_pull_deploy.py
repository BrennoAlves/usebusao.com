#!/usr/bin/env python3
"""
Deploy seguro por pull manual com trava de CI + rollback automático.

Fluxo principal:
1) valida working tree limpa
2) git fetch + resolve SHA alvo (origin/main)
3) valida checks do GitHub para o SHA alvo
4) backup SQLite
5) git pull --ff-only
6) alembic upgrade head
7) restart do serviço
8) smoke checks HTTP + query mínima de integridade no banco
9) em falha: rollback automático (código + DB + restart)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


PASS_CONCLUSIONS = {"success", "neutral", "skipped"}


class DeployError(RuntimeError):
    """Erro de deploy com mensagem amigável para operação."""


def now_iso() -> str:
    """Timestamp UTC em ISO para logs de operação."""
    return datetime.now(timezone.utc).isoformat()


def run_cmd(cmd: list[str], *, cwd: Path | None = None) -> str:
    """Executa comando shell e retorna stdout. Lança DeployError em falha."""
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        check=False,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()
        stdout = (proc.stdout or "").strip()
        msg = stderr or stdout or f"Falha executando: {' '.join(cmd)}"
        raise DeployError(msg)
    return (proc.stdout or "").strip()


def detect_repo_root() -> Path:
    """Resolve raiz do repositório git corrente."""
    root = run_cmd(["git", "rev-parse", "--show-toplevel"])
    return Path(root).resolve()


def read_json_url(url: str, headers: dict[str, str]) -> dict[str, Any]:
    """Faz GET HTTP JSON sem dependências externas."""
    req = Request(url, headers=headers, method="GET")
    try:
        with urlopen(req, timeout=20) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)
    except (HTTPError, URLError, TimeoutError) as exc:
        raise DeployError(f"Falha consultando GitHub API: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise DeployError(f"Resposta inválida da GitHub API para {url}") from exc


def parse_required_checks(raw_checks: list[str]) -> list[str]:
    """Normaliza argumentos --required-check (aceita repetição e CSV)."""
    checks: list[str] = []
    for raw in raw_checks:
        for part in raw.split(","):
            item = part.strip()
            if item and item not in checks:
                checks.append(item)
    return checks


@dataclass
class CheckStatus:
    """Resultado da verificação de checks no commit alvo."""

    ok: bool
    reason: str
    summary: dict[str, Any]


def validate_remote_checks(
    *,
    repo: str,
    sha: str,
    required_checks: list[str],
    github_token: str | None = None,
) -> CheckStatus:
    """Valida se o SHA remoto está apto para deploy."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "usebusao-safe-pull-deploy",
    }
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    checks_url = f"https://api.github.com/repos/{repo}/commits/{sha}/check-runs?per_page=100"
    status_url = f"https://api.github.com/repos/{repo}/commits/{sha}/status"

    checks_payload = read_json_url(checks_url, headers)
    status_payload = read_json_url(status_url, headers)

    check_runs = checks_payload.get("check_runs", []) or []
    check_map = {run.get("name"): (run.get("status"), run.get("conclusion")) for run in check_runs}

    summary: dict[str, Any] = {
        "status_state": status_payload.get("state"),
        "required_checks": required_checks,
        "check_runs_found": sorted([name for name in check_map.keys() if name]),
    }

    if required_checks:
        missing: list[str] = []
        pending: list[str] = []
        failed: list[str] = []

        for check_name in required_checks:
            info = check_map.get(check_name)
            if not info:
                missing.append(check_name)
                continue
            status, conclusion = info
            if status != "completed":
                pending.append(check_name)
            elif conclusion not in PASS_CONCLUSIONS:
                failed.append(check_name)

        if missing:
            return CheckStatus(
                ok=False,
                reason=f"Checks obrigatórios ausentes no SHA {sha}: {', '.join(missing)}",
                summary={**summary, "missing": missing},
            )
        if pending:
            return CheckStatus(
                ok=False,
                reason=f"Checks obrigatórios ainda em execução: {', '.join(pending)}",
                summary={**summary, "pending": pending},
            )
        if failed:
            return CheckStatus(
                ok=False,
                reason=f"Checks obrigatórios falharam: {', '.join(failed)}",
                summary={**summary, "failed": failed},
            )
        return CheckStatus(ok=True, reason="Checks obrigatórios aprovados.", summary=summary)

    # Fallback (sem required_check explícito): usa combined status.
    state = status_payload.get("state")
    if state != "success":
        return CheckStatus(
            ok=False,
            reason=f"Combined status do commit não está green (state={state}).",
            summary=summary,
        )
    return CheckStatus(ok=True, reason="Combined status green.", summary=summary)


def ensure_clean_worktree(repo_root: Path) -> None:
    """Bloqueia deploy se houver alterações locais rastreadas."""
    try:
        run_cmd(["git", "diff", "--quiet"], cwd=repo_root)
        run_cmd(["git", "diff", "--cached", "--quiet"], cwd=repo_root)
    except DeployError as exc:
        raise DeployError(
            "Working tree não está limpa (arquivos rastreados alterados). "
            "Commit/stash antes de rodar deploy seguro."
        ) from exc


def build_smoke_urls(health_url: str) -> list[str]:
    """Monta conjunto padrão de smoke URLs a partir da URL de health."""
    parsed = urlsplit(health_url)
    if not parsed.scheme or not parsed.netloc:
        raise DeployError(f"--health-url inválida: {health_url}")
    base = f"{parsed.scheme}://{parsed.netloc}"
    return [health_url, urljoin(base, "/"), urljoin(base, "/adoado/login")]


def http_smoke(urls: list[str]) -> dict[str, int]:
    """Executa smoke GET e exige HTTP 200 em todas as URLs."""
    out: dict[str, int] = {}
    for url in urls:
        req = Request(url, method="GET")
        try:
            with urlopen(req, timeout=15) as resp:
                status = int(resp.status)
                out[url] = status
                if status != 200:
                    raise DeployError(f"Smoke falhou em {url}: status={status}")
        except (HTTPError, URLError, TimeoutError) as exc:
            raise DeployError(f"Smoke falhou em {url}: {exc}") from exc
    return out


def sqlite_backup(db_path: Path, backup_dir: Path) -> Path:
    """Gera backup consistente do SQLite usando comando .backup."""
    if not db_path.exists():
        raise DeployError(f"Banco SQLite não encontrado em {db_path}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"usebusao_pre_deploy_{stamp}.db"

    # Preferir sqlite3 .backup; fallback para cópia simples se sqlite3 não existir.
    sqlite3_bin = shutil.which("sqlite3")
    if sqlite3_bin:
        run_cmd([sqlite3_bin, str(db_path), f".backup '{backup_path}'"])
    else:
        shutil.copy2(db_path, backup_path)
    return backup_path


def sqlite_integrity_check(db_path: Path) -> dict[str, int]:
    """Executa query mínima de integridade nas tabelas principais."""
    if not db_path.exists():
        raise DeployError(f"Banco SQLite não encontrado em {db_path}")

    with sqlite3.connect(str(db_path)) as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM empresas")
        empresas = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM rotas")
        rotas = int(cur.fetchone()[0])
    return {"empresas": empresas, "rotas": rotas}


def restart_service(service: str) -> None:
    """Reinicia serviço systemd alvo."""
    run_cmd(["sudo", "systemctl", "restart", service])
    run_cmd(["systemctl", "is-active", service])


def write_state(state_file: Path, payload: dict[str, Any], log_file: Path) -> None:
    """Persiste último estado e append de log operacional."""
    payload = {"timestamp": now_iso(), **payload}
    state_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    state_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    with log_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def print_status(state_file: Path, log_file: Path) -> int:
    """Exibe último estado gravado e últimas linhas de log."""
    if not state_file.exists():
        print("Nenhum estado de deploy seguro registrado ainda.")
        return 0

    state = json.loads(state_file.read_text(encoding="utf-8"))
    print("=== Último estado ===")
    print(json.dumps(state, indent=2, ensure_ascii=False))

    if log_file.exists():
        lines = log_file.read_text(encoding="utf-8").splitlines()
        tail = lines[-5:]
        if tail:
            print("\n=== Últimos 5 eventos ===")
            for line in tail:
                print(line)
    return 0


def parse_args() -> argparse.Namespace:
    """CLI arguments."""
    parser = argparse.ArgumentParser(description="Deploy seguro com trava de CI e rollback automático.")
    parser.add_argument("--branch", default="main", help="Branch remota para deploy (default: main)")
    parser.add_argument("--service", default="usebusao", help="Serviço systemd para restart")
    parser.add_argument(
        "--db-path",
        default="/home/ubuntu/horariobus/usebusao.db",
        help="Caminho do SQLite em produção",
    )
    parser.add_argument(
        "--health-url",
        default="http://127.0.0.1:8000/health",
        help="URL de health para smoke checks",
    )
    parser.add_argument(
        "--repo",
        default="BrennoAlves/horariobus",
        help="Repo GitHub no formato owner/name",
    )
    parser.add_argument(
        "--required-check",
        action="append",
        default=["tests-unit-integration"],
        help="Nome do check obrigatório no GitHub (pode repetir ou passar CSV)",
    )
    parser.add_argument(
        "--backup-dir",
        default="/tmp",
        help="Diretório para backup SQLite antes do deploy",
    )
    parser.add_argument(
        "--state-file",
        default="/tmp/usebusao_safe_pull_state.json",
        help="Arquivo com último resultado do safe pull deploy",
    )
    parser.add_argument(
        "--log-file",
        default="/tmp/usebusao_safe_pull_log.jsonl",
        help="Arquivo append-only de histórico do safe pull deploy",
    )
    parser.add_argument(
        "--github-token-env",
        default="GITHUB_TOKEN",
        help="Nome da env var com token do GitHub API (opcional em repositório público)",
    )
    parser.add_argument("--status", action="store_true", help="Mostra último estado e sai.")
    parser.add_argument("--dry-run", action="store_true", help="Não executa pull/migrate/restart.")
    return parser.parse_args()


def main() -> int:
    """Entry point do deploy seguro."""
    args = parse_args()
    state_file = Path(args.state_file)
    log_file = Path(args.log_file)

    if args.status:
        return print_status(state_file, log_file)

    repo_root = detect_repo_root()
    db_path = Path(args.db_path)
    backup_dir = Path(args.backup_dir)
    required_checks = parse_required_checks(args.required_check)
    github_token = None
    if args.github_token_env:
        github_token = str((os.environ.get(args.github_token_env) or "")).strip() or None

    previous_sha = ""
    target_sha = ""
    backup_path: Path | None = None

    try:
        ensure_clean_worktree(repo_root)
        previous_sha = run_cmd(["git", "rev-parse", "HEAD"], cwd=repo_root)

        run_cmd(["git", "fetch", "origin", args.branch], cwd=repo_root)
        target_sha = run_cmd(["git", "rev-parse", f"origin/{args.branch}"], cwd=repo_root)

        if target_sha == previous_sha:
            write_state(
                state_file,
                {
                    "status": "noop",
                    "reason": "HEAD já está no commit remoto alvo.",
                    "repo_root": str(repo_root),
                    "sha": previous_sha,
                },
                log_file,
            )
            print("Sem alterações para deploy (repo já atualizado).")
            return 0

        checks = validate_remote_checks(
            repo=args.repo,
            sha=target_sha,
            required_checks=required_checks,
            github_token=github_token,
        )
        if not checks.ok:
            write_state(
                state_file,
                {
                    "status": "blocked",
                    "reason": checks.reason,
                    "target_sha": target_sha,
                    "current_sha": previous_sha,
                    "checks": checks.summary,
                },
                log_file,
            )
            print(f"Deploy bloqueado: {checks.reason}")
            return 2

        if args.dry_run:
            write_state(
                state_file,
                {
                    "status": "dry_run_ok",
                    "reason": "Checks aprovados; dry-run sem executar deploy.",
                    "target_sha": target_sha,
                    "current_sha": previous_sha,
                    "checks": checks.summary,
                },
                log_file,
            )
            print("Dry-run: checks aprovados. Nenhuma alteração aplicada.")
            return 0

        backup_path = sqlite_backup(db_path, backup_dir)

        run_cmd(["git", "pull", "--ff-only", "origin", args.branch], cwd=repo_root)
        run_cmd([".venv/bin/alembic", "upgrade", "head"], cwd=repo_root)
        restart_service(args.service)
        time.sleep(3)

        smoke_urls = build_smoke_urls(args.health_url)
        smoke_status = http_smoke(smoke_urls)
        db_counts = sqlite_integrity_check(db_path)

        write_state(
            state_file,
            {
                "status": "success",
                "reason": "Deploy concluído com sucesso.",
                "target_sha": target_sha,
                "previous_sha": previous_sha,
                "backup_path": str(backup_path),
                "smoke_status": smoke_status,
                "db_counts": db_counts,
            },
            log_file,
        )
        print("Deploy seguro concluído com sucesso.")
        return 0

    except Exception as exc:
        reason = str(exc)
        rollback_ok = False
        rollback_error = ""

        # Só tenta rollback se já havia SHA anterior e backup do banco.
        if previous_sha and backup_path and backup_path.exists():
            try:
                run_cmd(["git", "reset", "--hard", previous_sha], cwd=repo_root)
                shutil.copy2(backup_path, db_path)
                restart_service(args.service)
                rollback_ok = True
            except Exception as rollback_exc:  # pragma: no cover - caminho extremo
                rollback_error = str(rollback_exc)

        write_state(
            state_file,
            {
                "status": "failed",
                "reason": reason,
                "target_sha": target_sha or None,
                "previous_sha": previous_sha or None,
                "backup_path": str(backup_path) if backup_path else None,
                "rollback_ok": rollback_ok,
                "rollback_error": rollback_error or None,
            },
            log_file,
        )

        if rollback_ok:
            print(f"Deploy falhou e rollback foi aplicado: {reason}")
        else:
            print(f"Deploy falhou sem rollback completo: {reason}")
            if rollback_error:
                print(f"Erro no rollback: {rollback_error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
