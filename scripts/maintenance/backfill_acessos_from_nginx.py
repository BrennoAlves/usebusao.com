"""
Backfill conservador de acessos a partir de logs do Nginx.

Objetivo:
- Recuperar acessos que ficaram de fora por regressão de tracking.
- Evitar duplicidade em métricas já válidas.

Regras de recuperação:
1) Home ("/") com status 200:
   - Inserir quando NÃO houver source/origem/ref/utm_source
   - OU quando o user-agent for WhatsApp/Telegram (webview bloqueado antes)
2) Rota ("/rota/{id|slug}") com status 200:
   - Inserir apenas quando o user-agent for WhatsApp/Telegram

Uso (dry-run):
    .venv/bin/python -m scripts.maintenance.backfill_acessos_from_nginx --dry-run

Uso (aplicar):
    .venv/bin/python -m scripts.maintenance.backfill_acessos_from_nginx --apply
"""

from __future__ import annotations

import argparse
import gzip
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app.services.estatisticas import EstatisticasService

LOG_PATTERN = re.compile(
    r"^(?P<ip>\S+) \S+ \S+ \[(?P<ts>[^\]]+)\] "
    r'"(?P<method>[A-Z]+) (?P<target>\S+) [^"]+" '
    r'(?P<status>\d{3}) \S+ "[^"]*" "(?P<ua>[^"]*)"$'
)
ROTA_PATTERN = re.compile(r"^/rota/(?P<id>\d+|[\w-]+)$")


def iter_log_lines(paths: list[Path]):
    for path in paths:
        if not path.exists():
            continue
        if path.suffix == ".gz":
            with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    yield line.rstrip("\n")
        else:
            with path.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    yield line.rstrip("\n")


def parse_nginx_timestamp(raw: str) -> datetime:
    # Exemplo: 13/Feb/2026:21:55:35 -0300
    dt_local = datetime.strptime(raw, "%d/%b/%Y:%H:%M:%S %z")
    return dt_local.astimezone(UTC).replace(tzinfo=None)


def is_webview_whatsapp_telegram(user_agent: str | None) -> bool:
    if not user_agent:
        return False
    ua = user_agent.lower()
    return ("whatsapp" in ua) or ("telegram" in ua)


def pick_tracking_source(target: str) -> str | None:
    query = parse_qs(urlsplit(target).query, keep_blank_values=False)
    for key in ("source", "origem", "ref", "utm_source"):
        values = query.get(key)
        if values and values[0]:
            return values[0]
    return None


def build_access_candidate(line: str) -> dict | None:
    m = LOG_PATTERN.match(line)
    if not m:
        return None

    method = m.group("method")
    status = int(m.group("status"))
    if method != "GET" or status != 200:
        return None

    target = m.group("target")
    path = urlsplit(target).path
    user_agent = m.group("ua") or None

    # Reusa o mesmo filtro de bots do serviço atualizado.
    if EstatisticasService.should_ignore_user_agent(user_agent):
        return None

    is_webview = is_webview_whatsapp_telegram(user_agent)
    tracking_source = pick_tracking_source(target)
    origem_norm = EstatisticasService.normalizar_origem(tracking_source)

    rota_match = ROTA_PATTERN.match(path)
    rota_ref = rota_match.group("id") if rota_match else None
    rota_id = int(rota_ref) if rota_ref and rota_ref.isdigit() else None

    # Regra conservadora de recuperação.
    should_backfill = False
    if path == "/":
        should_backfill = (origem_norm is None) or is_webview
    elif rota_match is not None:
        should_backfill = is_webview

    if not should_backfill:
        return None

    timestamp_utc = parse_nginx_timestamp(m.group("ts"))
    ip = m.group("ip")

    return {
        "rota_id": rota_id,
        "rota_ref": rota_ref,
        "is_route_path": rota_match is not None,
        "origem": origem_norm,
        "ip_hash": EstatisticasService.hash_ip(ip),
        "user_agent": user_agent[:255] if user_agent else None,
        "timestamp": timestamp_utc.strftime("%Y-%m-%d %H:%M:%S"),
        "raw_line": line,
    }


def already_exists(cur: sqlite3.Cursor, item: dict) -> bool:
    # Evita inserir linhas idênticas ao que já existe.
    query = """
        SELECT 1
        FROM acessos
        WHERE rota_id IS ?
          AND origem IS ?
          AND ip_hash IS ?
          AND user_agent IS ?
          AND timestamp = ?
        LIMIT 1
    """
    return (
        cur.execute(
            query,
            (
                item["rota_id"],
                item["origem"],
                item["ip_hash"],
                item["user_agent"],
                item["timestamp"],
            ),
        ).fetchone()
        is not None
    )


def resolve_rota_id(cur: sqlite3.Cursor, item: dict) -> int | None:
    """Resolve rota_id por id numérico ou slug em /rota/{...}."""
    rota_id = item.get("rota_id")
    if rota_id is not None:
        return int(rota_id)

    rota_ref = item.get("rota_ref")
    if not rota_ref or str(rota_ref).isdigit():
        return None

    row = cur.execute(
        "SELECT id FROM rotas WHERE slug = ? LIMIT 1",
        (str(rota_ref),),
    ).fetchone()
    if not row:
        return None
    return int(row[0])


def run(db_path: Path, logs: list[Path], dry_run: bool, date_from: str | None) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    from_cutoff: datetime | None = None
    if date_from:
        from_cutoff = datetime.strptime(date_from, "%Y-%m-%d")

    scanned = 0
    candidates = 0
    skipped_existing = 0
    inserted = 0

    for line in iter_log_lines(logs):
        scanned += 1
        item = build_access_candidate(line)
        if not item:
            continue

        if from_cutoff:
            ts = datetime.strptime(item["timestamp"], "%Y-%m-%d %H:%M:%S")
            if ts < from_cutoff:
                continue

        candidates += 1

        if item.get("is_route_path"):
            resolved_rota_id = resolve_rota_id(cur, item)
            if resolved_rota_id is None:
                continue
            item["rota_id"] = resolved_rota_id

        if already_exists(cur, item):
            skipped_existing += 1
            continue

        if not dry_run:
            cur.execute(
                """
                INSERT INTO acessos (rota_id, origem, ip_hash, user_agent, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    item["rota_id"],
                    item["origem"],
                    item["ip_hash"],
                    item["user_agent"],
                    item["timestamp"],
                ),
            )
        inserted += 1

    if not dry_run:
        conn.commit()
    conn.close()

    modo = "DRY_RUN" if dry_run else "APPLY"
    print(f"[{modo}] scanned={scanned}")
    print(f"[{modo}] candidates={candidates}")
    print(f"[{modo}] skipped_existing={skipped_existing}")
    print(f"[{modo}] to_insert={inserted}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill de acessos via logs nginx")
    parser.add_argument("--db-path", default="usebusao.db")
    parser.add_argument(
        "--log-path",
        action="append",
        default=[],
        help="Caminho de log (pode repetir). Se vazio, usa padrões do /var/log/nginx.",
    )
    parser.add_argument(
        "--date-from",
        default=None,
        help="Filtra itens a partir desta data (YYYY-MM-DD).",
    )
    parser.add_argument("--apply", action="store_true", help="Aplica inserções no banco")
    parser.add_argument("--dry-run", action="store_true", help="Somente simulação")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dry_run = True
    if args.apply and not args.dry_run:
        dry_run = False

    db_path = Path(args.db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"Banco não encontrado: {db_path}")

    if args.log_path:
        logs = [Path(p) for p in args.log_path]
    else:
        logs = sorted(
            Path("/var/log/nginx").glob("usebusao_access.log*"), key=lambda p: p.stat().st_mtime
        )  # processa do mais antigo para o mais novo

    run(db_path=db_path, logs=logs, dry_run=dry_run, date_from=args.date_from)


if __name__ == "__main__":
    main()
