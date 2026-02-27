"""add slug to rotas

Revision ID: d1e2f3a4b5c6
Revises: 22802223e7ca
Create Date: 2026-02-27 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import unicodedata
import re


# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _gerar_slug(numero: str, nome: str) -> str:
    texto = f"{numero}-{nome}"
    texto = texto.replace("/", "-")
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^\w\s-]", "", texto.lower())
    return re.sub(r"[-\s]+", "-", texto).strip("-")


def upgrade() -> None:
    # 1. Add nullable slug column
    op.add_column('rotas', sa.Column('slug', sa.String(200), nullable=True))

    # 2. Populate slugs from numero + nome using Python
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, numero, nome FROM rotas")).fetchall()

    seen_slugs: set[str] = set()
    for row in rows:
        slug = _gerar_slug(row[1], row[2])
        # Handle duplicates by appending id
        if slug in seen_slugs:
            slug = f"{slug}-{row[0]}"
        seen_slugs.add(slug)
        conn.execute(
            sa.text("UPDATE rotas SET slug = :slug WHERE id = :id"),
            {"slug": slug, "id": row[0]}
        )

    # 3. Make non-nullable and add unique index (SQLite needs batch mode)
    with op.batch_alter_table('rotas') as batch_op:
        batch_op.alter_column('slug', nullable=False)
        batch_op.create_index('ix_rotas_slug', ['slug'], unique=True)


def downgrade() -> None:
    with op.batch_alter_table('rotas') as batch_op:
        batch_op.drop_index('ix_rotas_slug')
        batch_op.drop_column('slug')
