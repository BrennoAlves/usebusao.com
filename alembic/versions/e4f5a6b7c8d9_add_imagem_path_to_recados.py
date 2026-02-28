"""add imagem_path to recados

Revision ID: e4f5a6b7c8d9
Revises: 22802223e7ca
Create Date: 2026-02-28 19:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4f5a6b7c8d9'
down_revision: Union[str, None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'recados',
        sa.Column('imagem_path', sa.String(512), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('recados', 'imagem_path')
