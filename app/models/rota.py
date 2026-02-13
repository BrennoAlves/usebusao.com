from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base

if TYPE_CHECKING:
    from .empresa import Empresa
    from .horario import Horario
    from .mudanca_horario import MudancaHorario
    from .acesso import Acesso
    from .problema_rota import ProblemaRota
    from .horario_especial import HorarioEspecial


class Rota(Base):
    """Model representing a bus route."""

    __tablename__ = "rotas"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id"), nullable=False, index=True)
    numero: Mapped[str] = mapped_column(String(50), nullable=False)
    nome: Mapped[str] = mapped_column(String(255), nullable=False)
    origem: Mapped[str | None] = mapped_column(String(255), nullable=True)
    destino: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tipo: Mapped[str | None] = mapped_column(String(50), nullable=True)  # urbano, intermunicipal, etc.
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    empresa: Mapped[Empresa] = relationship("Empresa", back_populates="rotas")
    horarios: Mapped[list[Horario]] = relationship(
        "Horario", back_populates="rota", cascade="all, delete-orphan"
    )
    mudancas: Mapped[list[MudancaHorario]] = relationship(
        "MudancaHorario", back_populates="rota", cascade="all, delete-orphan"
    )
    acessos: Mapped[list[Acesso]] = relationship(
        "Acesso", back_populates="rota", cascade="all, delete-orphan"
    )
    problemas: Mapped[list[ProblemaRota]] = relationship(
        "ProblemaRota", back_populates="rota", cascade="all, delete-orphan"
    )
    horarios_especiais: Mapped[list[HorarioEspecial]] = relationship(
        "HorarioEspecial", back_populates="rota", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Rota(id={self.id}, numero='{self.numero}', nome='{self.nome}')>"
