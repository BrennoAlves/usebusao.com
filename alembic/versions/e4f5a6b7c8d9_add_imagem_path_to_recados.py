"""add imagem_path to recados

Revision ID: e4f5a6b7c8d9
Revises: 22802223e7ca
Create Date: 2026-02-28 19:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e4f5a6b7c8d9'
down_revision: str | None = 'd1e2f3a4b5c6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'recados',
        sa.Column('imagem_path', sa.String(512), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('recados', 'imagem_path')
