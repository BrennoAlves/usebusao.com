#!/usr/bin/env python3
"""
Deploy seguro: git pull + migrate + restart + smoke check + rollback.

Fluxo:
1) valida working tree limpa
2) git fetch + resolve SHA alvo
3) backup SQLite
4) git pull --ff-only
5) alembic upgrade head
6) restart do serviço
7) smoke checks HTTP + integridade do banco
8) em falha: rollback automático (código + DB + restart)

Testes devem ser rodados ANTES do push (pelo agente ou CI).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


class DeployError(RuntimeError):
    """Erro de deploy com mensagem amigável para operação."""


def now_iso() -> str:
    """Timestamp UTC em ISO para logs de operação."""
    return datetime.now(UTC).isoformat()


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


def resolver_uv() -> str:
    """Acha o binário do uv.

    Não basta confiar no PATH: o deploy roda por SSH não-interativo, que não
    carrega o perfil do shell, e o uv fica em ``~/.local/bin`` — fora do PATH
    mínimo. Sem resolver isso, o sync falharia com "uv: command not found".
    """
    achado = shutil.which("uv")
    if achado:
        return achado

    for candidato in (
        Path.home() / ".local" / "bin" / "uv",
        Path.home() / ".cargo" / "bin" / "uv",
        Path("/usr/local/bin/uv"),
    ):
        if candidato.is_file():
            return str(candidato)

    raise DeployError(
        "uv não encontrado no PATH nem em ~/.local/bin, ~/.cargo/bin ou "
        "/usr/local/bin. Sem ele o venv não acompanha o uv.lock."
    )


def sync_dependencias(repo_root: Path) -> None:
    """Alinha o venv ao uv.lock que acabou de chegar no pull.

    Este passo não existia, e o deploy passava verde com o venv na versão
    anterior. Foi assim que uma atualização do pillow fechando CVEs não chegou em
    produção: o uv.lock estava correto no repo e o servidor seguia com a versão
    velha, sem nenhum sinal.

    Roda antes do restart — senão o app sobe com o ambiente antigo — e antes do
    alembic, porque a migration usa o alembic do próprio venv.
    """
    run_cmd([resolver_uv(), "sync", "--frozen"], cwd=repo_root)


def detect_repo_root() -> Path:
    """Resolve raiz do repositório git corrente."""
    root = run_cmd(["git", "rev-parse", "--show-toplevel"])
    return Path(root).resolve()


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


def wait_for_health(
    health_url: str, timeout_seconds: int = 30, interval_seconds: float = 1.0
) -> None:
    """Aguarda o serviço responder 200 em health_url, com tentativas até o timeout.

    Evita falso negativo quando o uvicorn ainda está subindo: numa e2-micro
    (CPU compartilhada) o bind pode levar mais que poucos segundos sob contenção.
    """
    deadline = time.monotonic() + timeout_seconds
    last_error = "nenhuma tentativa"
    while time.monotonic() < deadline:
        req = Request(health_url, method="GET")
        try:
            with urlopen(req, timeout=5) as resp:  # nosec B310 - URL fixa de health (http localhost)
                if int(resp.status) == 200:
                    return
                last_error = f"status={resp.status}"
        except (HTTPError, URLError, TimeoutError) as exc:
            last_error = str(exc)
        time.sleep(interval_seconds)
    raise DeployError(
        f"Serviço não respondeu 200 em {health_url} após {timeout_seconds}s: {last_error}"
    )


def http_smoke(urls: list[str]) -> dict[str, int]:
    """Executa smoke GET e exige HTTP 200 em todas as URLs."""
    out: dict[str, int] = {}
    for url in urls:
        req = Request(url, method="GET")
        try:
            with urlopen(req, timeout=15) as resp:  # nosec B310 - URLs de smoke fixas no deploy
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


def purgar_edge() -> str:
    """Limpa o cache da Cloudflare para o deploy chegar em quem já usa o site.

    Sem isto o edge continua servindo o HTML antigo — que aponta para a versão
    anterior do CSS — por até 5 minutos após o restart. Nunca derruba o deploy:
    o purge é otimização de propagação, não requisito de funcionamento.
    """
    try:
        import asyncio

        from app.utils.cloudflare import purgar_cache_cloudflare

        asyncio.run(purgar_cache_cloudflare())
        return "ok"
    except Exception as exc:
        return f"falhou: {exc}"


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
    parser = argparse.ArgumentParser(description="Deploy seguro: pull + migrate + restart + smoke.")
    parser.add_argument(
        "--branch", default="main", help="Branch remota para deploy (default: main)"
    )
    parser.add_argument("--service", default="usebusao", help="Serviço systemd para restart")
    parser.add_argument(
        "--db-path",
        default="/app/usebusao/usebusao.db",
        help="Caminho do SQLite em produção",
    )
    parser.add_argument(
        "--health-url",
        default="http://127.0.0.1:8000/health",
        help="URL de health para smoke checks",
    )
    parser.add_argument(
        "--health-timeout",
        type=int,
        default=30,
        help="Segundos para aguardar o serviço responder 200 em /health antes do smoke",
    )
    parser.add_argument(
        "--backup-dir",
        default="/tmp",  # nosec B108 - default configurável; servidor controlado
        help="Diretório para backup SQLite antes do deploy",
    )
    parser.add_argument(
        "--state-file",
        default="/tmp/usebusao_safe_pull_state.json",  # nosec B108 - default configurável
        help="Arquivo com último resultado do safe pull deploy",
    )
    parser.add_argument(
        "--log-file",
        default="/tmp/usebusao_safe_pull_log.jsonl",  # nosec B108 - default configurável
        help="Arquivo append-only de histórico do safe pull deploy",
    )
    parser.add_argument("--status", action="store_true", help="Mostra último estado e sai.")
    parser.add_argument(
        "--dry-run", action="store_true", help="Faz pull mas não executa migrate/restart."
    )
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

        backup_path = sqlite_backup(db_path, backup_dir)
        run_cmd(["git", "pull", "--ff-only", "origin", args.branch], cwd=repo_root)

        if args.dry_run:
            write_state(
                state_file,
                {
                    "status": "dry_run_ok",
                    "reason": "Pull feito; dry-run sem migrate/restart.",
                    "target_sha": target_sha,
                    "previous_sha": previous_sha,
                },
                log_file,
            )
            print("Dry-run: pull feito. Nenhuma alteração de serviço aplicada.")
            return 0

        sync_dependencias(repo_root)
        run_cmd([".venv/bin/alembic", "upgrade", "head"], cwd=repo_root)
        restart_service(args.service)
        wait_for_health(args.health_url, timeout_seconds=args.health_timeout)

        smoke_urls = build_smoke_urls(args.health_url)
        smoke_status = http_smoke(smoke_urls)
        db_counts = sqlite_integrity_check(db_path)
        purge_status = purgar_edge()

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
                "purge_edge": purge_status,
            },
            log_file,
        )
        print("Deploy seguro concluído com sucesso.")
        return 0

    except Exception as exc:
        reason = str(exc)
        rollback_ok = False
        rollback_error = ""

        if previous_sha and backup_path and backup_path.exists():
            try:
                run_cmd(["git", "reset", "--hard", previous_sha], cwd=repo_root)
                # O reset traz o uv.lock antigo de volta; sincronizar de novo
                # devolve o venv ao estado anterior. Sem isto, um deploy que
                # falhasse depois do sync deixaria código velho com dependência
                # nova.
                sync_dependencias(repo_root)
                shutil.copy2(backup_path, db_path)
                restart_service(args.service)
                rollback_ok = True
            except Exception as rollback_exc:  # pragma: no cover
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
