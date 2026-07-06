"""Model de voto sobre o redesign do site (gostou / não gostou)."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.timeutils import utcnow

from ..database import Base


class VotoDesign(Base):
    """Voto de um visitante sobre o novo design (uma linha por voto)."""

    __tablename__ = "votos_design"

    id: Mapped[int] = mapped_column(primary_key=True)
    gostou: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ip_origem: Mapped[str | None] = mapped_column(String(45), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def __repr__(self) -> str:
        return f"<VotoDesign(id={self.id}, gostou={self.gostou})>"
