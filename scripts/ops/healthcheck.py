#!/usr/bin/env python3
"""
Healthcheck periódico do usebusao com alertas Telegram.

Uso:
  python scripts/ops/healthcheck.py           # roda verificação
  python scripts/ops/healthcheck.py --test    # envia mensagem de teste no Telegram
  python scripts/ops/healthcheck.py --status  # exibe último estado salvo

Variáveis de ambiente (lidas do .env):
  TELEGRAM_BOT_TOKEN       token do bot Telegram
  TELEGRAM_CHAT_ID         id do chat/canal para alertas
  HEALTHCHECK_URL          URL do endpoint (default: http://127.0.0.1:8000/health)
  HEALTHCHECK_ALERT_COOLDOWN_MIN  minutos entre alertas repetidos de queda (default: 30)

Instalar systemd timer: ver scripts/ops/usebusao-healthcheck.service e .timer
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

STATE_FILE = Path("/tmp/usebusao_healthcheck_state.json")  # nosec B108 - caminho fixo de estado em servidor controlado


def _fmt_time(iso: str | None = None) -> str:
    try:
        dt = datetime.fromisoformat(iso) if iso else datetime.now(UTC)
        return dt.strftime("%d/%m · %H:%M UTC")
    except (ValueError, TypeError):
        return iso or "?"


def _fmt_duration(since_iso: str) -> str:
    try:
        since = datetime.fromisoformat(since_iso)
        total = int((datetime.now(UTC) - since).total_seconds())
        if total < 60:
            return f"{total}s"
        if total < 3600:
            return f"{total // 60} min"
        h, m = divmod(total // 60, 60)
        return f"{h}h {m}min" if m else f"{h}h"
    except (ValueError, TypeError):
        return "?"


def _load_env() -> None:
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
    return {
        "url": os.getenv("HEALTHCHECK_URL", "http://127.0.0.1:8000/health"),
        "tg_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "tg_chat": os.getenv("TELEGRAM_CHAT_ID", ""),
        "cooldown_min": os.getenv("HEALTHCHECK_ALERT_COOLDOWN_MIN", "30"),
    }


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _send_telegram(token: str, chat_id: str, text: str) -> bool:
    if not token or not chat_id:
        return False
    try:
        import httpx

        resp = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
        return resp.status_code == 200
    except Exception:
        return False


def _load_state() -> dict:
    if not STATE_FILE.exists():
        return {
            "app_down": False,
            "down_since": None,
            "last_alert_sent": None,
            "consecutive_failures": 0,
            "last_check": None,
        }
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {
            "app_down": False,
            "down_since": None,
            "last_alert_sent": None,
            "consecutive_failures": 0,
            "last_check": None,
        }


def _save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _check_health(url: str, timeout: int = 10) -> tuple[bool, str]:
    """Retorna (ok, detalhe)."""
    try:
        import httpx

        resp = httpx.get(url, timeout=timeout, follow_redirects=False)
        if resp.status_code == 200:
            return True, f"HTTP {resp.status_code}"
        return False, f"HTTP {resp.status_code}"
    except Exception as exc:
        return False, str(exc)


def run_check(cfg: dict[str, str]) -> int:
    state = _load_state()
    now = _now_iso()
    was_down = state.get("app_down", False)
    cooldown = timedelta(minutes=int(cfg["cooldown_min"]))

    ok, detail = _check_health(cfg["url"])
    state["last_check"] = now

    if ok:
        if was_down:
            down_since = state.get("down_since")
            duration = _fmt_duration(down_since) if down_since else "?"
            msg = (
                f"CC — usebusao\n\n"
                f"Voltou. Não que eu estivesse preocupada.\n\n"
                f"🟢  ONLINE\n"
                f"⏱   ficou fora por {duration}\n"
                f"⚙️   {detail}"
            )
            print(msg)
            _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)

        state["app_down"] = False
        state["down_since"] = None
        state["last_alert_sent"] = None
        state["consecutive_failures"] = 0
        _save_state(state)
        return 0

    # App está fora
    state["consecutive_failures"] = state.get("consecutive_failures", 0) + 1

    if not was_down:
        state["app_down"] = True
        state["down_since"] = now
        state["last_alert_sent"] = now
        msg = (
            f"CC — usebusao\n\n"
            f"O sistema parou. Estou observando.\n\n"
            f"🔴  OFFLINE\n"
            f"⏱   {_fmt_time(now)}\n"
            f"⚙️   {detail}"
        )
        print(msg, file=sys.stderr)
        _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
    else:
        last_alert = state.get("last_alert_sent")
        should_alert = True
        if last_alert:
            try:
                last_dt = datetime.fromisoformat(last_alert)
                should_alert = datetime.now(UTC) - last_dt >= cooldown
            except ValueError:
                pass

        if should_alert:
            failures = state["consecutive_failures"]
            down_since = state.get("down_since")
            duration = _fmt_duration(down_since) if down_since else "?"
            msg = (
                f"CC — usebusao\n\n"
                f"Ainda offline. Já faz algum tempo.\n\n"
                f"🔴  OFFLINE  ·  {failures} checks\n"
                f"⏱   fora há {duration}\n"
                f"⚙️   {detail}"
            )
            print(msg, file=sys.stderr)
            _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
            state["last_alert_sent"] = now
        else:
            print(f"App fora ({state['consecutive_failures']} checks). Cooldown ativo.")

    _save_state(state)
    return 1


def run_test(cfg: dict[str, str]) -> int:
    if not cfg["tg_token"] or not cfg["tg_chat"]:
        print("TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID precisam estar definidos.")
        return 1

    ok, detail = _check_health(cfg["url"])
    status = f"🟢  ONLINE  ·  {detail}" if ok else f"🔴  OFFLINE  ·  {detail}"
    msg = f"CC — usebusao\n\nContrato verificado. Estou de olho.\n\n{status}\n🕐  {_fmt_time()}"
    sent = _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
    print(f"App: {status}")
    print(f"Telegram: {'enviado' if sent else 'falhou'}")
    return 0 if sent else 1


def run_status() -> int:
    if not STATE_FILE.exists():
        print("Nenhum estado salvo ainda.")
        return 0
    state = _load_state()
    print(json.dumps(state, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Healthcheck periódico do usebusao.")
    parser.add_argument("--test", action="store_true", help="Envia mensagem de teste no Telegram")
    parser.add_argument("--status", action="store_true", help="Exibe último estado salvo")
    args = parser.parse_args()

    if args.status:
        return run_status()

    cfg = _get_config()
    return run_test(cfg) if args.test else run_check(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
