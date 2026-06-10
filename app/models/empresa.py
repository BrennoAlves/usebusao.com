"""Model de empresa de ônibus (Del Rei, DKN, Edilson, etc.)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .log_execucao import LogExecucao
    from .rota import Rota


class Empresa(Base):
    """Empresa de ônibus cadastrada (Del Rei, DKN, Edilson, etc.)."""

    __tablename__ = "empresas"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    nome: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    site_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ultima_atualizacao: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    rotas: Mapped[list[Rota]] = relationship(
        "Rota", back_populates="empresa", cascade="all, delete-orphan"
    )
    logs: Mapped[list[LogExecucao]] = relationship(
        "LogExecucao", back_populates="empresa", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Empresa(id={self.id}, nome='{self.nome}', slug='{self.slug}')>"
