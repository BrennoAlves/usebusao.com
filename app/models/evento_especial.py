"""Model de evento especial (Carnaval, Natal, etc.) com horários diferenciados."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .horario_especial import HorarioEspecial


class EventoEspecial(Base):
    """Evento com horários especiais para rotas específicas."""

    __tablename__ = "eventos_especiais"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    nome: Mapped[str] = mapped_column(String(255), nullable=False)
    tema: Mapped[str] = mapped_column(String(50), default="default", nullable=False)
    data_inicio: Mapped[date] = mapped_column(Date, nullable=False)
    data_fim: Mapped[date] = mapped_column(Date, nullable=False)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    # Relationships
    horarios: Mapped[list[HorarioEspecial]] = relationship(
        "HorarioEspecial", back_populates="evento", cascade="all, delete-orphan"
    )

    @property
    def status(self) -> str:
        """Retorna status do evento: ativo, futuro ou expirado."""
        hoje = date.today()
        if not self.ativo:
            return "inativo"
        if hoje < self.data_inicio:
            return "futuro"
        if hoje > self.data_fim:
            return "expirado"
        return "ativo"

    def __repr__(self) -> str:
        return f"<EventoEspecial(id={self.id}, nome='{self.nome}', tema='{self.tema}')>"
