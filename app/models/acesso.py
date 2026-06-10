"""Model de acesso/visita a páginas, usado para estatísticas de uso."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .rota import Rota


class Acesso(Base):
    """Registro de visita a uma página de rota, usado nas estatísticas."""

    __tablename__ = "acessos"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rota_id: Mapped[int | None] = mapped_column(
        ForeignKey("rotas.id", ondelete="CASCADE"), index=True, nullable=True
    )
    origem: Mapped[str | None] = mapped_column(String(50), index=True)
    ip_hash: Mapped[str | None] = mapped_column(
        String(64), index=True
    )  # IP hasheado para privacidade (LGPD)
    user_agent: Mapped[str | None] = mapped_column(String(255))
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now(), index=True
    )

    rota: Mapped["Rota"] = relationship(back_populates="acessos")

    __table_args__ = (Index("ix_acessos_rota_timestamp", "rota_id", "timestamp"),)

    def __repr__(self) -> str:
        return f"<Acesso(id={self.id}, rota_id={self.rota_id}, timestamp={self.timestamp})>"
