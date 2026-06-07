"""Model de eventos de engajamento da pagina 404 e do jogo 'Linha 404'.

Diferente de :class:`Acesso`, registra interacao com o jogo (inicio e finais
alcancados) alem da visita humana a propria pagina 404. Como o jogo so carrega
via JavaScript, bots nao geram esses eventos.
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.timeutils import utcnow

from ..database import Base


class Evento404(Base):
    """Evento de engajamento da pagina 404/jogo."""

    __tablename__ = "eventos_404"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tipo: Mapped[str] = mapped_column(String(20), index=True)
    # Preenchido apenas quando tipo == "jogo_final" (ex: "final_bom").
    final_id: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), index=True)  # IP hasheado (privacidade)
    user_agent: Mapped[str | None] = mapped_column(String(255))
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now(), index=True
    )

    __table_args__ = (Index("ix_eventos_404_tipo_timestamp", "tipo", "timestamp"),)

    def __repr__(self) -> str:
        return f"<Evento404(id={self.id}, tipo={self.tipo}, final_id={self.final_id})>"
