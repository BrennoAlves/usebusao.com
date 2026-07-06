"""adiciona votos_design

Cria a tabela votos_design, que registra o voto dos visitantes sobre o novo
design do site (gostou / nao gostou), uma linha por voto.

Revision ID: c7d8e9f0a1b2
Revises: b2c3d4e5f6a7
Create Date: 2026-07-05 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7d8e9f0a1b2"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "votos_design",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("gostou", sa.Boolean(), nullable=False),
        sa.Column("ip_origem", sa.String(length=45), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("votos_design", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_votos_design_ip_origem"), ["ip_origem"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("votos_design", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_votos_design_ip_origem"))
    op.drop_table("votos_design")
