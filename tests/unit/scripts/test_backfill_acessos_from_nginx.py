"""Testes do backfill de acessos por logs nginx."""

from __future__ import annotations

import sqlite3

from scripts.maintenance.backfill_acessos_from_nginx import build_access_candidate, run


def _prepare_db(path: str) -> None:
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE rotas (id INTEGER PRIMARY KEY, slug TEXT NOT NULL)")
    cur.execute(
        """
        CREATE TABLE acessos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rota_id INTEGER NULL,
            origem TEXT NULL,
            ip_hash TEXT NULL,
            user_agent TEXT NULL,
            timestamp TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def test_build_access_candidate_aceita_rota_por_slug_em_webview():
    line = (
        "1.1.1.1 - - [13/Feb/2026:21:55:35 -0300] "
        '"GET /rota/linha-centro HTTP/1.1" 200 321 "-" "WhatsApp/2.24.1"'
    )

    candidate = build_access_candidate(line)

    assert candidate is not None
    assert candidate["is_route_path"] is True
    assert candidate["rota_ref"] == "linha-centro"
    assert candidate["rota_id"] is None


def test_run_resolve_rota_id_por_slug_e_insere(tmp_path):
    db_path = tmp_path / "backfill.db"
    log_path = tmp_path / "access.log"

    _prepare_db(str(db_path))
    conn = sqlite3.connect(str(db_path))
    conn.execute("INSERT INTO rotas (id, slug) VALUES (?, ?)", (42, "linha-centro"))
    conn.commit()
    conn.close()

    log_path.write_text(
        "1.1.1.1 - - [13/Feb/2026:21:55:35 -0300] "
        '"GET /rota/linha-centro HTTP/1.1" 200 321 "-" "WhatsApp/2.24.1"\n',
        encoding="utf-8",
    )

    run(db_path=db_path, logs=[log_path], dry_run=False, date_from=None)

    conn = sqlite3.connect(str(db_path))
    row = conn.execute("SELECT rota_id, user_agent FROM acessos LIMIT 1").fetchone()
    conn.close()

    assert row is not None
    assert row[0] == 42
    assert "WhatsApp" in row[1]
