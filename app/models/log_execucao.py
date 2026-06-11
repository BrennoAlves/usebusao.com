"""Model de log de execução de scraping por empresa."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .empresa import Empresa
from ..constants import LogStatus


class LogExecucao(Base):
    """Log de execução de uma operação de scraping por empresa."""

    __tablename__ = "logs_execucao"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False, index=True
    )
    empresa_id: Mapped[int | None] = mapped_column(
        ForeignKey("empresas.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(50), nullable=False)  # sucesso, erro ou aviso
    operacao: Mapped[str] = mapped_column(
        String(100), nullable=False
    )  # scraping, atualização, etc.
    detalhes: Mapped[str | None] = mapped_column(Text, nullable=True)
    duracao_segundos: Mapped[float | None] = mapped_column(nullable=True)
    rotas_atualizadas: Mapped[int | None] = mapped_column(nullable=True)
    horarios_atualizados: Mapped[int | None] = mapped_column(nullable=True)

    empresa: Mapped[Empresa | None] = relationship("Empresa", back_populates="logs")

    # mantido por compatibilidade retroativa — prefira LogStatus
    STATUS_SUCCESS = LogStatus.SUCCESS
    STATUS_ERROR = LogStatus.ERROR
    STATUS_WARNING = LogStatus.WARNING

    def __repr__(self) -> str:
        return f"<LogExecucao(id={self.id}, status='{self.status}', timestamp={self.timestamp})>"
