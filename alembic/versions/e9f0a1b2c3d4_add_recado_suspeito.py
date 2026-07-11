"""adiciona suspeito e motivo_suspeita em recados

Anti-spam brando: o formulario de contato passa a salvar sempre e apenas marcar
mensagens suspeitas (token expirado, Turnstile nao validado, sem checkbox) em vez
de descartar. Estas colunas guardam a marca e o motivo para triagem no painel.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-07-11 19:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e9f0a1b2c3d4"
down_revision: str | None = "d8e9f0a1b2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotente: só adiciona colunas/índice que ainda não existem (o create_all
    # do boot pode ter adiantado parte do schema neste repo).
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("recados")}
    indices = {i["name"] for i in inspector.get_indexes("recados")}

    with op.batch_alter_table("recados", schema=None) as batch_op:
        if "suspeito" not in cols:
            batch_op.add_column(
                sa.Column("suspeito", sa.Boolean(), nullable=False, server_default=sa.false())
            )
        if "motivo_suspeita" not in cols:
            batch_op.add_column(
                sa.Column("motivo_suspeita", sa.String(length=200), nullable=True)
            )
        if "ix_recados_suspeito" not in indices:
            batch_op.create_index(batch_op.f("ix_recados_suspeito"), ["suspeito"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("recados", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_recados_suspeito"))
        batch_op.drop_column("motivo_suspeita")
        batch_op.drop_column("suspeito")
