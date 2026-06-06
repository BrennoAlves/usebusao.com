"""Model de problema reportado em uma rota (feedback de usuários)."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base


class ProblemaRota(Base):
    """Model representing a problem reported by a user for a specific route."""

    __tablename__ = "problemas_rota"

    id: Mapped[int] = mapped_column(primary_key=True)
    rota_id: Mapped[int] = mapped_column(ForeignKey("rotas.id"), nullable=False, index=True)
    texto: Mapped[str] = mapped_column(String(500), nullable=False)
    data_criacao: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolvido: Mapped[bool] = mapped_column(Boolean, default=False)
    ip_origem: Mapped[str | None] = mapped_column(String(45), nullable=True)

    # Relationships
    rota = relationship("Rota", back_populates="problemas")
