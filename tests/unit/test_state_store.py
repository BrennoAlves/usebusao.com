"""Testes do state_store — o SQLite leve de sessões e rate-limits.

O módulo passou a reaproveitar a conexão por thread em vez de abrir uma por
operação (ganho real: `rate_record` de ~1,8ms para ~0,045ms de mediana). O preço
é que o estado ruim deixa de se curar sozinho na chamada seguinte, então estes
testes cobrem justamente a recuperação: conexão morta, transação presa e troca
de caminho do banco.
"""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from app.config import get_settings
from app.utils import state_store


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Aponta o state_store para um banco descartável e limpa o cache de thread."""
    caminho = str(tmp_path / "state.db")
    monkeypatch.setattr(
        state_store, "get_settings", lambda: type("S", (), {"state_db_path": caminho})()
    )
    monkeypatch.setattr(state_store, "_schema_pronto", set())
    if hasattr(state_store._local, "conn"):
        state_store._descartar(state_store._local.conn)
        del state_store._local.conn
    yield caminho
    if hasattr(state_store._local, "conn"):
        state_store._descartar(state_store._local.conn)
        del state_store._local.conn


def test_grava_e_le(store):
    state_store.rate_record("contato", "1.2.3.4")
    assert state_store.rate_count("contato", "1.2.3.4", 600) == 1


def test_reconecta_depois_de_conexao_fechada(store):
    """Conexão morta não pode envenenar todas as operações seguintes.

    Antes do reaproveitamento isso nunca acontecia — cada operação abria a sua.
    Sem descartar no erro, a thread ficaria presa num `ProgrammingError` eterno.
    """
    state_store.rate_record("contato", "1.2.3.4")

    # Mata a conexão cacheada por baixo, como um erro de I/O faria.
    state_store._local.conn.close()

    with pytest.raises(sqlite3.ProgrammingError):
        state_store.rate_record("contato", "1.2.3.4")

    # A operação seguinte precisa se curar sozinha, sem restart do processo.
    state_store.rate_record("contato", "1.2.3.4")
    assert state_store.rate_count("contato", "1.2.3.4", 600) == 2


def test_erro_no_bloco_nao_deixa_transacao_presa(store):
    """Transação aberta seguraria o write-lock do banco para outros processos."""
    state_store.rate_record("contato", "1.2.3.4")

    with pytest.raises(sqlite3.OperationalError):
        with state_store._conn() as conn:
            conn.execute("INSERT INTO tabela_que_nao_existe VALUES (1)")

    # Outra conexão precisa conseguir escrever — se a transação tivesse ficado
    # aberta, isto levantaria "database is locked".
    externa = sqlite3.connect(store, timeout=2)
    try:
        externa.execute(
            "INSERT INTO rate_events VALUES (?, ?, ?)", ("outro", "9.9.9.9", time.time())
        )
        externa.commit()
    finally:
        externa.close()

    assert state_store.rate_count("outro", "9.9.9.9", 600) == 1


def test_interrupcao_tambem_libera_o_lock(store):
    """KeyboardInterrupt não é Exception — precisa cair no mesmo descarte."""
    with pytest.raises(KeyboardInterrupt):
        with state_store._conn() as conn:
            conn.execute("INSERT INTO rate_events VALUES (?, ?, ?)", ("x", "1.1.1.1", time.time()))
            raise KeyboardInterrupt

    externa = sqlite3.connect(store, timeout=2)
    try:
        externa.execute("INSERT INTO rate_events VALUES (?, ?, ?)", ("y", "2.2.2.2", time.time()))
        externa.commit()
    finally:
        externa.close()

    assert state_store.rate_count("y", "2.2.2.2", 600) == 1


def test_troca_de_caminho_reconecta(store, tmp_path, monkeypatch):
    """Com o caminho congelado na conexão, a escrita sumiria no banco antigo."""
    state_store.rate_record("contato", "1.2.3.4")
    assert state_store.rate_count("contato", "1.2.3.4", 600) == 1

    novo = str(tmp_path / "outro.db")
    monkeypatch.setattr(
        state_store, "get_settings", lambda: type("S", (), {"state_db_path": novo})()
    )

    # Banco novo: começa zerado, e o schema precisa ter sido criado nele.
    assert state_store.rate_count("contato", "1.2.3.4", 600) == 0
    state_store.rate_record("contato", "1.2.3.4")
    assert state_store.rate_count("contato", "1.2.3.4", 600) == 1


def test_threads_nao_compartilham_conexao(store):
    """Conexão de sqlite3 não atravessa thread — cada uma tem a sua."""
    erros: list[BaseException] = []

    def trabalhar(n: int) -> None:
        try:
            for _ in range(20):
                state_store.rate_record("carga", f"10.0.0.{n}")
                state_store.rate_count("carga", f"10.0.0.{n}", 600)
        except BaseException as exc:  # noqa: BLE001 - queremos qualquer falha
            erros.append(exc)

    threads = [threading.Thread(target=trabalhar, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not erros, f"falhas em thread: {erros}"
    assert state_store.rate_count("carga", "10.0.0.3", 600) == 20


def test_get_settings_real_continua_funcionando():
    """Sanidade: a fixture troca get_settings; confirma que o de verdade serve."""
    assert isinstance(get_settings().state_db_path, str)
