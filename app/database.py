"""
Configuração do banco de dados (SQLAlchemy assíncrono).

Define o engine async, factory de sessões, e funções utilitárias como
remoção de acentos para busca SQLite e inicialização/encerramento do banco.
"""

import unicodedata
from collections.abc import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_logger, get_settings

settings = get_settings()


def remove_accents(input_str: str | None) -> str | None:
    """Normalize string by removing accents."""
    if input_str is None:
        return None
    nfkd_form = unicodedata.normalize("NFKD", str(input_str))
    return "".join([c for c in nfkd_form if not unicodedata.combining(c)])


def get_sync_database_url() -> str:
    """
    Returns the database URL for synchronous use (e.g. scripts).
    Replaces sqlite+aiosqlite scheme with sqlite.
    """
    return settings.database_url.replace("sqlite+aiosqlite", "sqlite")


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    pass


# Async engine for FastAPI
async_engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    future=True,
)


# Register SQLite functions
@event.listens_for(async_engine.sync_engine, "connect")
def _on_connect(dbapi_connection, connection_record):
    """Register custom SQLite functions."""
    try:
        # Check if it's a SQLite connection by looking for create_function
        if hasattr(dbapi_connection, "create_function"):
            dbapi_connection.create_function("unaccent", 1, remove_accents)
    except Exception as e:
        # Log error or pass if not sqlite
        get_logger().warning(f"Error registering sqlite functions: {e}")


# Async session factory
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency to get database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except SQLAlchemyError:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """Initialize database tables.

    NOTA: o caminho oficial de schema é o Alembic (rodado no deploy via
    `alembic upgrade head`). Estas linhas existem porque a tabela
    `animais_adocao` e suas colunas ainda não têm migration própria —
    o ideal é migrá-las para o Alembic e remover este bloco. Veja o ponto
    #4 da revisão de arquitetura.
    """
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        # Migrar colunas novas (SQLite ADD COLUMN). Se a coluna já existe o
        # SQLite lança "duplicate column name" — isso é esperado e ignorado.
        # Qualquer outro erro deve propagar em vez de ser engolido silenciosamente.
        for col_sql in [
            "ALTER TABLE animais_adocao ADD COLUMN codigo_gestao VARCHAR(50)",
            "ALTER TABLE animais_adocao ADD COLUMN motivo_remocao VARCHAR(200)",
            "ALTER TABLE animais_adocao ADD COLUMN removido_em DATETIME",
            "ALTER TABLE animais_adocao ADD COLUMN removido_por VARCHAR(20)",
        ]:
            try:
                await conn.execute(text(col_sql))
            except OperationalError as e:
                if "duplicate column name" not in str(e).lower():
                    raise


async def close_db():
    """Close database connections."""
    await async_engine.dispose()
