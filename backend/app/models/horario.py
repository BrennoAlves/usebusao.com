from datetime import datetime, time
from sqlalchemy import String, DateTime, ForeignKey, Time, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


class Horario(Base):
    """Model representing a bus schedule time."""

    __tablename__ = "horarios"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rota_id: Mapped[int] = mapped_column(ForeignKey("rotas.id"), nullable=False, index=True)
    dia_semana: Mapped[int] = mapped_column(Integer, nullable=False)  # 0=Monday, 6=Sunday
    hora: Mapped[time] = mapped_column(Time, nullable=False)
    observacao: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    rota: Mapped["Rota"] = relationship("Rota", back_populates="horarios")

    # Day name mapping
    DIAS_SEMANA = {
        0: "Segunda-feira",
        1: "Terça-feira",
        2: "Quarta-feira",
        3: "Quinta-feira",
        4: "Sexta-feira",
        5: "Sábado",
        6: "Domingo",
    }

    @property
    def dia_nome(self) -> str:
        """Get the day name in Portuguese."""
        return self.DIAS_SEMANA.get(self.dia_semana, "Desconhecido")

    def __repr__(self) -> str:
        return f"<Horario(id={self.id}, rota_id={self.rota_id}, dia={self.dia_semana}, hora={self.hora})>"
