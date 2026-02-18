#!/usr/bin/env python3
"""Orquestrador simples de execução de testes locais."""
from __future__ import annotations

import argparse
import subprocess
import sys


def run(cmd: list[str]) -> int:
    """Executa comando e repassa o exit code."""
    print(f"🔄 {' '.join(cmd)}")
    proc = subprocess.run(cmd)
    return proc.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Runner de suíte de testes do UseBusao.")
    parser.add_argument(
        "--scope",
        choices=("gate", "all", "live"),
        default="gate",
        help="gate=unit+integration sem live_scraper; all=tudo; live=só live_scraper",
    )
    args = parser.parse_args()

    if args.scope == "gate":
        cmd = [
            ".venv/bin/pytest",
            "tests/unit",
            "tests/integration",
            "-m",
            "not live_scraper",
            "--cov=app",
            "--cov-report=term-missing",
        ]
    elif args.scope == "live":
        cmd = [
            ".venv/bin/pytest",
            "tests/integration/scrapers",
            "-m",
            "live_scraper",
            "-v",
        ]
    else:
        cmd = [".venv/bin/pytest", "tests", "-v", "--cov=app", "--cov-report=term-missing"]

    return run(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
