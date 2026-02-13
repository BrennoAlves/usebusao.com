"""add eventos especiais tables

Revision ID: a1b2c3d4e5f6
Revises: 22802223e7ca
Create Date: 2026-02-13 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = '22802223e7ca'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'eventos_especiais',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('nome', sa.String(length=255), nullable=False),
        sa.Column('tema', sa.String(length=50), nullable=False, server_default='default'),
        sa.Column('data_inicio', sa.Date(), nullable=False),
        sa.Column('data_fim', sa.Date(), nullable=False),
        sa.Column('descricao', sa.Text(), nullable=True),
        sa.Column('ativo', sa.Boolean(), nullable=False, server_default=sa.text('1')),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )

    op.create_table(
        'horarios_especiais',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('evento_id', sa.Integer(), nullable=False),
        sa.Column('rota_id', sa.Integer(), nullable=False),
        sa.Column('dia_semana', sa.Integer(), nullable=False),
        sa.Column('hora', sa.Time(), nullable=False),
        sa.Column('observacao', sa.String(length=255), nullable=True),
        sa.Column('nota', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['evento_id'], ['eventos_especiais.id']),
        sa.ForeignKeyConstraint(['rota_id'], ['rotas.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_horarios_especiais_evento_id', 'horarios_especiais', ['evento_id'])
    op.create_index('ix_horarios_especiais_rota_id', 'horarios_especiais', ['rota_id'])


def downgrade() -> None:
    op.drop_index('ix_horarios_especiais_rota_id', table_name='horarios_especiais')
    op.drop_index('ix_horarios_especiais_evento_id', table_name='horarios_especiais')
    op.drop_table('horarios_especiais')
    op.drop_table('eventos_especiais')
