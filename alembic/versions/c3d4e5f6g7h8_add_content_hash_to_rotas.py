"""add content_hash to rotas

Revision ID: a1b2c3d4e5f6
Revises: 58bd26220a87
Create Date: 2026-01-31 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6g7h8'
down_revision: str | None = '58bd26220a87'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('rotas', sa.Column('content_hash', sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column('rotas', 'content_hash')
