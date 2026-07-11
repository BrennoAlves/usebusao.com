"""adiciona erros_app

Cria a tabela erros_app, que registra as falhas silenciosas da aplicacao
(rejeicoes anti-spam do contato, Turnstile, notificacoes) para correcao
proativa no painel admin. Agrupada por contexto+mensagem com contador.

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-07-11 18:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8e9f0a1b2c3"
down_revision: str | None = "c7d8e9f0a1b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotente: neste repo as tabelas-base nascem via create_all no boot, então
    # a tabela pode já existir. Só cria se faltar (evita "table already exists").
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("erros_app"):
        return

    op.create_table(
        "erros_app",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("contexto", sa.String(length=80), nullable=False),
        sa.Column("mensagem", sa.String(length=300), nullable=False),
        sa.Column("detalhes", sa.Text(), nullable=True),
        sa.Column("ocorrencias", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("criada_em", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("ultima_em", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("resolvido", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("erros_app", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_erros_app_contexto"), ["contexto"], unique=False)
        batch_op.create_index(batch_op.f("ix_erros_app_criada_em"), ["criada_em"], unique=False)
        batch_op.create_index(batch_op.f("ix_erros_app_ultima_em"), ["ultima_em"], unique=False)
        batch_op.create_index(batch_op.f("ix_erros_app_resolvido"), ["resolvido"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("erros_app", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_erros_app_resolvido"))
        batch_op.drop_index(batch_op.f("ix_erros_app_ultima_em"))
        batch_op.drop_index(batch_op.f("ix_erros_app_criada_em"))
        batch_op.drop_index(batch_op.f("ix_erros_app_contexto"))
    op.drop_table("erros_app")
