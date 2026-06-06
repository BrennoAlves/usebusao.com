"""Model de associação entre Evento Especial e Rota."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .evento_especial import EventoEspecial
    from .rota import Rota


class EventoRota(Base):
    """
    Tabela de associação explícita entre Evento e Rota.
    Permite que uma rota faça parte de um evento mesmo sem horários cadastrados.
    """

    __tablename__ = "eventos_rotas"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    evento_id: Mapped[int] = mapped_column(
        ForeignKey("eventos_especiais.id"), nullable=False, index=True
    )
    rota_id: Mapped[int] = mapped_column(ForeignKey("rotas.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    # Relationships
    evento: Mapped[EventoEspecial] = relationship("EventoEspecial")
    rota: Mapped[Rota] = relationship("Rota")

    def __repr__(self) -> str:
        return f"<EventoRota(evento={self.evento_id}, rota={self.rota_id})>"
