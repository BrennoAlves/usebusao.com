"""adiciona dias em mudancas_horarios

A frase pública de uma mudança ("A saída das 09:30 deixou de existir") só
sabia o dia quando a mudança pegava um dia só. Com quadros que têm colunas
como "SEGUNDA E SEXTA", uma mudança de terça a quinta saía sem dia nenhum e
parecia que a saída tinha acabado de vez. Esta coluna guarda os dias ("1,2,3").

Revision ID: a1c2e3f4b5d6
Revises: f1a2b3c4d5e6
Create Date: 2026-09-27 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c2e3f4b5d6"
down_revision: str | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotente: o create_all do boot pode ter adiantado a coluna.
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("mudancas_horarios")}

    with op.batch_alter_table("mudancas_horarios", schema=None) as batch_op:
        if "dias" not in cols:
            batch_op.add_column(sa.Column("dias", sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("mudancas_horarios", schema=None) as batch_op:
        batch_op.drop_column("dias")
