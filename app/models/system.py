"""Models de sistema: SyncLog para rastreamento de sincronizações e LogLevel."""
from datetime import datetime, timezone
from enum import Enum
from sqlalchemy import String, DateTime, Integer, Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

class LogLevel(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"

class SyncLog(Base):
    """Log de sincronização para auditoria de atualizações."""
    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    level: Mapped[LogLevel] = mapped_column(SQLEnum(LogLevel), default=LogLevel.INFO)
    route_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    message: Mapped[str] = mapped_column(String(500))
    details: Mapped[str | None] = mapped_column(String, nullable=True) # JSON ou texto longo
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc)
    )

    def __repr__(self):
        return f"<SyncLog(level={self.level}, msg={self.message})>"
