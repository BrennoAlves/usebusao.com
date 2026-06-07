"""adiciona eventos_404

Cria a tabela eventos_404, que registra o engajamento humano com a pagina 404
e com o jogo "Linha 404" (view da pagina, inicio do jogo e finais alcancados).

Revision ID: b2c3d4e5f6a7
Revises: a7b8c9d0e1f2
Create Date: 2026-06-06 21:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "eventos_404",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("final_id", sa.String(length=50), nullable=True),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("timestamp", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("eventos_404", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_eventos_404_tipo"), ["tipo"], unique=False)
        batch_op.create_index(batch_op.f("ix_eventos_404_final_id"), ["final_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_eventos_404_ip_hash"), ["ip_hash"], unique=False)
        batch_op.create_index(batch_op.f("ix_eventos_404_timestamp"), ["timestamp"], unique=False)
        batch_op.create_index(
            "ix_eventos_404_tipo_timestamp", ["tipo", "timestamp"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("eventos_404", schema=None) as batch_op:
        batch_op.drop_index("ix_eventos_404_tipo_timestamp")
        batch_op.drop_index(batch_op.f("ix_eventos_404_timestamp"))
        batch_op.drop_index(batch_op.f("ix_eventos_404_ip_hash"))
        batch_op.drop_index(batch_op.f("ix_eventos_404_final_id"))
        batch_op.drop_index(batch_op.f("ix_eventos_404_tipo"))
    op.drop_table("eventos_404")
