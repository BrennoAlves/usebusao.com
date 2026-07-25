"""remove a tabela sync_logs

O único produtor de `sync_logs` era `app/services/update_manager.py`, que não
tinha chamador em produção e foi deletado: os scripts manuais passaram a usar o
mesmo caminho do scheduler (`executar_scraping` → `scrape_empresas` → diff), que
loga em `logs_execucao`. Sem produtor, a tabela só guardava histórico morto e um
segundo log paralelo ao `LogExecucao` no painel admin.

Escrita à mão: o `env.py` deste repo expõe um `target_metadata` vazio (nenhum
model é importado lá), então `--autogenerate` emitiria drop de todas as tabelas.

Revision ID: f1a2b3c4d5e6
Revises: e9f0a1b2c3d4
Create Date: 2026-07-25 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e9f0a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotente: em bancos novos (create_all já sem o model) a tabela não existe.
    if sa.inspect(op.get_bind()).has_table("sync_logs"):
        op.drop_table("sync_logs")


def downgrade() -> None:
    op.create_table(
        "sync_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        # NOT NULL como no model original (`Mapped[LogLevel]`, sem `| None`).
        sa.Column(
            "level",
            sa.Enum("INFO", "WARNING", "ERROR", name="loglevel"),
            nullable=False,
        ),
        sa.Column("route_number", sa.String(length=20), nullable=True),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("details", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
