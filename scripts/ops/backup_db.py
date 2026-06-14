#!/usr/bin/env python3
"""
Backup diário do SQLite para Cloud Storage + notificação Telegram.

Uso:
  python scripts/ops/backup_db.py           # roda backup completo
  python scripts/ops/backup_db.py --test    # valida config sem fazer backup

Variáveis de ambiente (lidas do .env):
  DATABASE_URL             caminho do banco (ex: sqlite+aiosqlite:////app/usebusao/usebusao.db)
  GCS_BACKUP_BUCKET        nome do bucket GCS (ex: usebusao-backups-prod)
  GCS_BACKUP_RETENTION_DAYS dias para manter backups (default: 7)
  TELEGRAM_BOT_TOKEN       token do bot Telegram
  TELEGRAM_CHAT_ID         id do chat/canal para alertas

Instalar systemd timer: ver scripts/ops/usebusao-backup.service e .timer
"""

from __future__ import annotations

import argparse
import gzip
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path


def _load_env() -> None:
    """Carrega .env se disponível (silencioso se python-dotenv não instalado)."""
    try:
        from dotenv import load_dotenv

        env_file = Path(__file__).parent.parent.parent / ".env"
        if env_file.exists():
            load_dotenv(env_file)
    except ImportError:
        pass


def _get_config() -> dict[str, str]:
    import os

    _load_env()
    raw_url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:////app/usebusao/usebusao.db")
    # Remove prefixos do SQLAlchemy para obter caminho real
    db_path = raw_url
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if db_path.startswith(prefix):
            db_path = db_path[len(prefix) :]
            break

    # Resolve caminhos relativos a partir da raiz do app (3 níveis acima de scripts/ops/)
    resolved = Path(db_path)
    if not resolved.is_absolute():
        app_root = Path(__file__).resolve().parent.parent.parent
        resolved = (app_root / db_path).resolve()

    return {
        "db_path": str(resolved),
        "bucket": os.getenv("GCS_BACKUP_BUCKET", ""),
        "retention_days": os.getenv("GCS_BACKUP_RETENTION_DAYS", "7"),
        "tg_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "tg_chat": os.getenv("TELEGRAM_CHAT_ID", ""),
    }


def _fmt_time(dt: datetime | None = None) -> str:
    d = dt or datetime.now(UTC)
    return d.strftime("%d/%m · %H:%M UTC")


def _send_telegram(token: str, chat_id: str, text: str) -> None:
    """Envia mensagem Telegram; falha silenciosa para não bloquear o backup."""
    if not token or not chat_id:
        return
    try:
        import httpx

        httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
    except Exception:
        pass


def _sqlite_hot_backup(db_path: Path, dest: Path) -> None:
    """Backup consistente usando API nativa do sqlite3 (seguro com app ativo)."""
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _verify_sqlite_integrity(path: Path) -> None:
    """Confere que o backup é um SQLite íntegro antes de subir ao GCS.

    Roda PRAGMA integrity_check; levanta RuntimeError se o arquivo estiver
    corrompido, evitando enviar um backup inútil.
    """
    conn = sqlite3.connect(str(path))
    try:
        resultado = conn.execute("PRAGMA integrity_check").fetchone()
    finally:
        conn.close()
    if not resultado or resultado[0] != "ok":
        raise RuntimeError(f"integridade do backup falhou: {resultado}")


def _compress(src: Path, dest: Path) -> None:
    with open(src, "rb") as f_in, gzip.open(dest, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)


def _gcloud_storage(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gcloud", "storage", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _upload_to_gcs(gz_path: Path, bucket: str, remote_name: str) -> None:
    gcs_dest = f"gs://{bucket}/backups/{remote_name}"
    result = _gcloud_storage("cp", str(gz_path), gcs_dest)
    if result.returncode != 0:
        raise RuntimeError(f"gcloud storage cp falhou: {(result.stderr or result.stdout).strip()}")


def _rotate_old_backups(bucket: str, retention_days: int) -> list[str]:
    """Remove backups com mais de retention_days dias do GCS. Retorna lista removida."""
    result = _gcloud_storage("ls", f"gs://{bucket}/backups/")
    if result.returncode != 0:
        return []

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    removed: list[str] = []

    for line in result.stdout.splitlines():
        line = line.strip()
        if not line.endswith(".db.gz"):
            continue
        # Extrai timestamp do nome: usebusao_backup_YYYYMMDD_HHMMSS.db.gz
        filename = line.split("/")[-1]
        try:
            parts = filename.replace(".db.gz", "").split("_")
            # partes: ["usebusao", "backup", "YYYYMMDD", "HHMMSS"]
            date_str = parts[2] + parts[3]
            file_dt = datetime.strptime(date_str, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        except (IndexError, ValueError):
            continue

        if file_dt < cutoff:
            del_result = _gcloud_storage("rm", line)
            if del_result.returncode == 0:
                removed.append(filename)

    return removed


def _validate_config(cfg: dict[str, str]) -> list[str]:
    errors: list[str] = []
    if not cfg["bucket"]:
        errors.append("GCS_BACKUP_BUCKET não definido")
    if not cfg["tg_token"]:
        errors.append("TELEGRAM_BOT_TOKEN não definido")
    if not cfg["tg_chat"]:
        errors.append("TELEGRAM_CHAT_ID não definido")
    if not Path(cfg["db_path"]).exists():
        errors.append(f"Banco não encontrado: {cfg['db_path']}")
    if shutil.which("gcloud") is None:
        errors.append("gcloud não encontrado no PATH")
    return errors


def run_test(cfg: dict[str, str]) -> int:
    """Valida configuração e envia mensagem de teste no Telegram."""
    errors = _validate_config(cfg)
    if errors:
        print("Erros de configuração:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("Configuração OK:")
    print(f"  DB: {cfg['db_path']}")
    print(f"  Bucket: gs://{cfg['bucket']}/backups/")
    print(f"  Retenção: {cfg['retention_days']} dias")
    print(f"  Telegram: chat {cfg['tg_chat']}")

    _send_telegram(
        cfg["tg_token"],
        cfg["tg_chat"],
        "CC — usebusao\n\nContrato verificado. Estou de olho.\n\n"
        f"📦  {cfg['bucket']}\n"
        f"🗄   {cfg['db_path']}\n"
        f"⏳  retenção: {cfg['retention_days']} dias",
    )
    print("Mensagem de teste enviada ao Telegram.")
    return 0


def run_backup(cfg: dict[str, str]) -> int:
    """Executa backup completo: hot backup → compressão → upload GCS → rotação."""
    errors = _validate_config(cfg)
    if errors:
        erros_fmt = "\n".join(f"✗  {e}" for e in errors)
        msg = f"CC — usebusao\n\nNão consigo cumprir o contrato. Faltam condições básicas.\n\n{erros_fmt}"
        print(msg)
        _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
        return 1

    db_path = Path(cfg["db_path"])
    bucket = cfg["bucket"]
    retention_days = int(cfg["retention_days"])
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    remote_name = f"usebusao_backup_{timestamp}.db.gz"

    tmp_dir = Path(tempfile.mkdtemp(prefix="usebusao_backup_"))
    tmp_db = tmp_dir / f"usebusao_backup_{timestamp}.db"
    tmp_gz = tmp_dir / f"usebusao_backup_{timestamp}.db.gz"

    try:
        print(f"[{timestamp}] Iniciando backup do SQLite...")
        _sqlite_hot_backup(db_path, tmp_db)

        print("Verificando integridade do backup...")
        _verify_sqlite_integrity(tmp_db)

        print("Comprimindo...")
        _compress(tmp_db, tmp_gz)
        tmp_db.unlink(missing_ok=True)

        size_kb = tmp_gz.stat().st_size // 1024
        print(f"Upload para gs://{bucket}/backups/{remote_name} ({size_kb} KB)...")
        _upload_to_gcs(tmp_gz, bucket, remote_name)
        tmp_gz.unlink(missing_ok=True)

        print("Rotacionando backups antigos...")
        removed = _rotate_old_backups(bucket, retention_days)
        removed_info = f"\n🗑   {len(removed)} antigo(s) removido(s)" if removed else ""

        msg = (
            f"CC — usebusao\n\n"
            f"Os dados foram preservados. Como esperado.\n\n"
            f"📦  {remote_name}\n"
            f"⚖️   {size_kb:,} KB  ·  expira em {retention_days} dias\n"
            f"🕐  {_fmt_time()}{removed_info}"
        )
        print(msg)
        _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
        return 0

    except Exception as exc:
        msg = (
            f"CC — usebusao\n\n"
            f"O backup falhou. Nem tudo dura para sempre — eu sei disso bem.\n\n"
            f"⚠️   {exc}"
        )
        print(msg, file=sys.stderr)
        _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
        return 1

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup diário do SQLite para GCS.")
    parser.add_argument("--test", action="store_true", help="Valida config sem fazer backup")
    args = parser.parse_args()

    cfg = _get_config()
    return run_test(cfg) if args.test else run_backup(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
