"""
Estado leve persistido em SQLite (sessões admin + rate-limits).

Sobrevive a restart do serviço sem depender de infraestrutura externa (Redis).
Usa um banco SQLite dedicado, separado do banco principal, para evitar
contenção. As operações são de baixo volume (login, envio de formulários,
checagem de sessão do admin), então sqlite3 síncrono é suficiente — desde que a
conexão seja reaproveitada por thread, ver ``_conn``.

O rate-limit geral do middleware (alto volume, por request) permanece em
memória de propósito — persistir aquilo no disco não compensa.
"""

import sqlite3
import threading
import time
from contextlib import contextmanager

from app.config import get_settings

_lock = threading.Lock()
_initialized = False

# Uma conexão por thread, reaproveitada. Conexão de sqlite3 não pode ser
# compartilhada entre threads, e o handler async pode acabar num worker do
# threadpool — então thread-local em vez de global.
_local = threading.local()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_settings().state_db_path, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _ensure_schema() -> None:
    global _initialized
    if _initialized:
        return
    with _lock:
        if _initialized:
            return
        conn = _connect()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS admin_sessions ("
                "token TEXT PRIMARY KEY, expires_at REAL NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS rate_events ("
                "scope TEXT NOT NULL, ip TEXT NOT NULL, ts REAL NOT NULL)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_rate_events_scope_ip ON rate_events(scope, ip)"
            )
            conn.commit()
        finally:
            conn.close()
        _initialized = True


@contextmanager
def _conn():
    """Empresta a conexão da thread, comitando ao final do bloco.

    Não fecha: abrir uma conexão por operação custava ~1,5ms de mediana e até
    ~20ms de pico, e isso bloqueia o event loop inteiro (o driver é síncrono e o
    app roda com um worker só). Reaproveitando, a mesma operação fica em ~0,01ms.
    O gargalo era o open — medido, `PRAGMA synchronous=NORMAL` não mudava nada,
    então a durabilidade continua a padrão.
    """
    _ensure_schema()
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    try:
        yield conn
        conn.commit()
    except Exception:
        # Sem o rollback a conexão fica com transação aberta e contamina a
        # próxima operação da mesma thread — que antes não acontecia porque cada
        # operação fechava a sua.
        conn.rollback()
        raise


# --- Sessões admin ---


def session_set(token: str, expires_at: float) -> None:
    """Cria/atualiza uma sessão com expiração (unix timestamp)."""
    with _conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO admin_sessions(token, expires_at) VALUES (?, ?)",
            (token, expires_at),
        )


def session_is_valid(token: str) -> bool:
    """Retorna True se a sessão existe e não expirou. Remove se expirada."""
    with _conn() as conn:
        row = conn.execute(
            "SELECT expires_at FROM admin_sessions WHERE token = ?", (token,)
        ).fetchone()
        if row is None:
            return False
        if time.time() > row[0]:
            conn.execute("DELETE FROM admin_sessions WHERE token = ?", (token,))
            return False
        return True


def session_delete(token: str) -> None:
    """Invalida uma sessão."""
    with _conn() as conn:
        conn.execute("DELETE FROM admin_sessions WHERE token = ?", (token,))


# --- Rate limiting (janela deslizante por escopo+ip) ---


def rate_record(scope: str, ip: str, ts: float | None = None) -> None:
    """Registra um evento (ex.: tentativa de login, envio de formulário)."""
    with _conn() as conn:
        conn.execute(
            "INSERT INTO rate_events(scope, ip, ts) VALUES (?, ?, ?)",
            (scope, ip, time.time() if ts is None else ts),
        )


def rate_count(scope: str, ip: str, window_seconds: float) -> int:
    """Conta eventos do escopo/ip dentro da janela; limpa os expirados."""
    cutoff = time.time() - window_seconds
    with _conn() as conn:
        conn.execute(
            "DELETE FROM rate_events WHERE scope = ? AND ip = ? AND ts < ?",
            (scope, ip, cutoff),
        )
        row = conn.execute(
            "SELECT COUNT(*) FROM rate_events WHERE scope = ? AND ip = ?", (scope, ip)
        ).fetchone()
        return int(row[0])


def rate_clear(scope: str, ip: str) -> None:
    """Zera os eventos de um escopo/ip (ex.: após login bem-sucedido)."""
    with _conn() as conn:
        conn.execute("DELETE FROM rate_events WHERE scope = ? AND ip = ?", (scope, ip))


def reset_all() -> None:
    """Limpa todo o estado persistido. Uso exclusivo de testes."""
    with _conn() as conn:
        conn.execute("DELETE FROM admin_sessions")
        conn.execute("DELETE FROM rate_events")
