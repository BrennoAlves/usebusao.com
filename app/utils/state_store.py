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
# Caminhos cujo schema já foi criado. Um set, e não um bool: o caminho vem das
# settings e pode mudar (teste que quer um state db por caso). Com bool, a
# segunda base ficaria sem tabela.
_schema_pronto: set[str] = set()

# Uma conexão por thread, reaproveitada. Conexão de sqlite3 não pode ser
# compartilhada entre threads, e o handler async pode acabar num worker do
# threadpool — então thread-local em vez de global.
_local = threading.local()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_settings().state_db_path, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _ensure_schema(caminho: str) -> None:
    if caminho in _schema_pronto:
        return
    with _lock:
        if caminho in _schema_pronto:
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
        _schema_pronto.add(caminho)


@contextmanager
def _conn():
    """Empresta a conexão da thread, comitando ao final do bloco.

    Não fecha no caminho feliz: abrir uma conexão por operação custava ~1,8ms de
    mediana e até ~33ms de pico, e isso bloqueia o event loop inteiro (o driver é
    síncrono e o app roda com um worker só). Reaproveitando, `rate_record` cai
    para ~0,045ms. O gargalo era o open — medido, `PRAGMA synchronous=NORMAL` não
    mudava nada, então a durabilidade continua a padrão.

    **No erro, descarta a conexão.** Enquanto cada operação abria e fechava a
    sua, qualquer estado ruim se curava na chamada seguinte. Com conexão
    persistente isso se perde: uma transação presa segura o write-lock do banco
    para os outros processos, e uma conexão fechada/inválida faz todas as
    operações seguintes daquela thread falharem para sempre. Fechar e limpar o
    cache devolve a auto-cura sem custo nenhum no caminho feliz.
    """
    caminho = get_settings().state_db_path
    _ensure_schema(caminho)

    conn = getattr(_local, "conn", None)
    # Reconecta se o caminho mudou: a conexão cacheada apontaria para o banco
    # antigo e as escritas sumiriam em silêncio.
    if conn is not None and getattr(_local, "caminho", None) != caminho:
        _descartar(conn)
        conn = None
    if conn is None:
        conn = _connect()
        _local.conn = conn
        _local.caminho = caminho

    try:
        yield conn
        conn.commit()
    except BaseException:
        # BaseException e não Exception: KeyboardInterrupt/CancelledError também
        # deixariam transação aberta segurando o lock indefinidamente.
        _descartar(conn)
        _local.conn = None
        raise


def _descartar(conn: sqlite3.Connection) -> None:
    """Fecha a conexão ignorando falha — o close já descarta transação pendente."""
    try:
        conn.close()
    except Exception:
        pass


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
