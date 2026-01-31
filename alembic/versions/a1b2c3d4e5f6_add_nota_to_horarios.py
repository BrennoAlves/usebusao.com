"""add nota to horarios

Revision ID: a1b2c3d4e5f6
Revises: 58bd26220a87
Create Date: 2026-01-30

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = '58bd26220a87'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('horarios', sa.Column('nota', sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column('horarios', 'nota')
