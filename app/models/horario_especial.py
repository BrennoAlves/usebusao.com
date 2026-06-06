"""Model de horário especial vinculado a um evento e rota."""

from __future__ import annotations

from datetime import datetime, time
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .evento_especial import EventoEspecial
    from .rota import Rota

from ..constants import get_dia_nome


class HorarioEspecial(Base):
    """Horário especial de uma rota durante um evento."""

    __tablename__ = "horarios_especiais"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    evento_id: Mapped[int] = mapped_column(
        ForeignKey("eventos_especiais.id"), nullable=False, index=True
    )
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
    evento: Mapped[EventoEspecial] = relationship("EventoEspecial", back_populates="horarios")
    rota: Mapped[Rota] = relationship("Rota", back_populates="horarios_especiais")

    @property
    def dia_nome(self) -> str:
        """Nome do dia em português."""
        return get_dia_nome(self.dia_semana)

    def __repr__(self) -> str:
        return f"<HorarioEspecial(id={self.id}, evento_id={self.evento_id}, rota_id={self.rota_id}, dia={self.dia_semana}, hora={self.hora})>"
