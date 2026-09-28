"""adiciona sentidos em mudancas_horarios

A frase pública de uma mudança não dizia de qual lado era a saída: quando uma
hora trocava de sentido, o site mostrava "deixou de existir" e "Nova saída" na
mesma hora (116, sábado 06:00). Esta coluna guarda os sentidos em JSON.

Registros antigos são preenchidos a partir de ``detalhes``, que o diff grava
como "Horário removido: 06:00 (Sábado — Saída de X, Saída de Y)". O que não
estiver nesse formato fica NULL, e a frase sai sem o lado, como antes.

Revision ID: b7e2c4d9f1a3
Revises: a1c2e3f4b5d6
Create Date: 2026-09-28 15:00:00.000000

"""

import json
import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e2c4d9f1a3"
down_revision: str | None = "a1c2e3f4b5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# "(Sábado — Saída de X, Saída de Y)" no fim do texto — ver diff._descrever_quando.
_QUANDO_COM_SENTIDOS = re.compile(r"\(([^()]*) — ([^()]*)\)\s*$")


def _sentidos_do_detalhe(detalhes: str | None) -> str | None:
    """Os sentidos citados no fim de ``detalhes``, em JSON; None se não houver."""
    achado = _QUANDO_COM_SENTIDOS.search(detalhes or "")
    if not achado:
        return None
    sentidos = [s.strip() for s in achado.group(2).split(", ") if s.strip()]
    return json.dumps(sentidos, ensure_ascii=False) if sentidos else None


def upgrade() -> None:
    # Idempotente: o create_all do boot pode ter adiantado a coluna.
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("mudancas_horarios")}

    with op.batch_alter_table("mudancas_horarios", schema=None) as batch_op:
        if "sentidos" not in cols:
            batch_op.add_column(sa.Column("sentidos", sa.Text(), nullable=True))

    linhas = bind.execute(
        sa.text(
            "SELECT id, detalhes FROM mudancas_horarios WHERE sentidos IS NULL "
            "AND tipo IN ('adicao', 'remocao', 'alteracao_horario')"
        )
    ).fetchall()
    for id_, detalhes in linhas:
        sentidos = _sentidos_do_detalhe(detalhes)
        if sentidos:
            bind.execute(
                sa.text("UPDATE mudancas_horarios SET sentidos = :s WHERE id = :id"),
                {"s": sentidos, "id": id_},
            )


def downgrade() -> None:
    with op.batch_alter_table("mudancas_horarios", schema=None) as batch_op:
        batch_op.drop_column("sentidos")
