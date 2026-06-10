"""Model de rota de ônibus com slug, observações e vínculo com empresa."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base


def gerar_slug_rota(numero: str, nome: str) -> str:
    """Gera slug URL a partir do número e nome da rota."""
    texto = f"{numero}-{nome}"
    # substitui / antes de remover especiais para não colapsar segmentos
    texto = texto.replace("/", "-")
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^\w\s-]", "", texto.lower())
    return re.sub(r"[-\s]+", "-", texto).strip("-")


if TYPE_CHECKING:
    from .acesso import Acesso
    from .empresa import Empresa
    from .horario import Horario
    from .horario_especial import HorarioEspecial
    from .mudanca_horario import MudancaHorario
    from .problema_rota import ProblemaRota


class Rota(Base):
    """Rota de ônibus com horários, slug e vínculo com a empresa."""

    __tablename__ = "rotas"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id"), nullable=False, index=True)
    numero: Mapped[str] = mapped_column(String(50), nullable=False)
    nome: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    origem: Mapped[str | None] = mapped_column(String(255), nullable=True)
    destino: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tipo: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )  # urbano, intermunicipal, etc.
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    horarios_fixos: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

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
