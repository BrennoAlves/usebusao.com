"""Model de horário de ônibus, vinculado a uma rota e dia da semana."""

from __future__ import annotations

from datetime import datetime, time
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .rota import Rota
from ..constants import get_dia_nome


class Horario(Base):
    """Model representing a bus schedule time."""

    __tablename__ = "horarios"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rota_id: Mapped[int] = mapped_column(ForeignKey("rotas.id"), nullable=False, index=True)
    dia_semana: Mapped[int] = mapped_column(Integer, nullable=False)  # 0=Monday, 6=Sunday
    hora: Mapped[time] = mapped_column(Time, nullable=False)
    observacao: Mapped[str | None] = mapped_column(String(255), nullable=True)
    nota: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    # Relationships
    rota: Mapped[Rota] = relationship("Rota", back_populates="horarios")

    @property
    def dia_nome(self) -> str:
        """Get the day name in Portuguese."""
        return get_dia_nome(self.dia_semana)

    def __repr__(self) -> str:
        return f"<Horario(id={self.id}, rota_id={self.rota_id}, dia={self.dia_semana}, hora={self.hora})>"
