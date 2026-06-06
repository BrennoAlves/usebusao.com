"""add adocao management columns

Adiciona as colunas de gestão/remoção da tabela animais_adocao ao controle
do Alembic. Essas colunas (codigo_gestao, motivo_remocao, removido_em,
removido_por) existiam apenas via ALTER TABLE ad-hoc no init_db; esta migration
passa a ser a fonte de verdade delas.

NOTA OPERACIONAL: em produção a tabela já possui estas colunas (criadas pelo
init_db). Por isso a reconciliação foi feita com `alembic stamp` desta revisão
em vez de rodar o upgrade. O upgrade abaixo só roda em bancos onde as colunas
ainda não existem (ex.: bases antigas).

Revision ID: a7b8c9d0e1f2
Revises: 5d1a80fc5e6d
Create Date: 2026-06-06 20:15:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "5d1a80fc5e6d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("animais_adocao") as batch_op:
        batch_op.add_column(sa.Column("codigo_gestao", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("motivo_remocao", sa.String(200), nullable=True))
        batch_op.add_column(sa.Column("removido_em", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("removido_por", sa.String(20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("animais_adocao") as batch_op:
        batch_op.drop_column("removido_por")
        batch_op.drop_column("removido_em")
        batch_op.drop_column("motivo_remocao")
        batch_op.drop_column("codigo_gestao")
