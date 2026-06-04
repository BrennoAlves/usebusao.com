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

STATE_FILE = Path("/tmp/usebusao_healthcheck_state.json")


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
            # Recuperação
            down_since = state.get("down_since", "desconhecido")
            msg = f"✅ usebusao RECUPERADO\nEsteve fora desde: {down_since}\nStatus: {detail}"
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
        # Primeira falha detectada
        state["app_down"] = True
        state["down_since"] = now
        state["last_alert_sent"] = now
        msg = (
            f"🚨 usebusao FORA DO AR\n"
            f"Detectado: {now}\n"
            f"Erro: {detail}\n"
            f"Próximo alerta em {cfg['cooldown_min']} min se não recuperar."
        )
        print(msg, file=sys.stderr)
        _send_telegram(cfg["tg_token"], cfg["tg_chat"], msg)
    else:
        # Já estava fora — alertar novamente se cooldown passou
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
            down_since = state.get("down_since", "desconhecido")
            msg = (
                f"🚨 usebusao AINDA FORA ({failures} checks consecutivos)\n"
                f"Fora desde: {down_since}\n"
                f"Erro: {detail}"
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
    status = "✅ ONLINE" if ok else f"❌ OFFLINE ({detail})"
    msg = f"🔧 usebusao Healthcheck: teste de configuração\nApp: {status}"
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
