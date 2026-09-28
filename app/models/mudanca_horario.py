"""Model de mudança de horário detectada pelo diff entre scrapes."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.utils.timeutils import utcnow

from ..database import Base

if TYPE_CHECKING:
    from .rota import Rota
from ..constants import MudancaTipo


class MudancaHorario(Base):
    """Registro de mudança de horário detectada pelo diff entre dois scrapes."""

    __tablename__ = "mudancas_horarios"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rota_id: Mapped[int] = mapped_column(ForeignKey("rotas.id"), nullable=False, index=True)
    data: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    tipo: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # adicao, remocao ou alteracao_horario
    detalhes: Mapped[str | None] = mapped_column(Text, nullable=True)
    dia_semana: Mapped[int | None] = mapped_column(nullable=True)
    # Dias da semana afetados, "1,2,3" — é o que deixa a frase pública dizer
    # "de terça a quinta" quando a mudança não pegou a semana inteira.
    # Registros antigos têm NULL e caem no `dia_semana`.
    dias: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Sentidos da mudança, em JSON (``["Saída de GIAROLA"]``) — é o que deixa a
    # frase pública dizer de onde sai a saída. Registros antigos têm NULL, ou o
    # que a migration conseguiu tirar do texto de ``detalhes``.
    sentidos: Mapped[str | None] = mapped_column(Text, nullable=True)
    hora_anterior: Mapped[str | None] = mapped_column(String(10), nullable=True)
    hora_nova: Mapped[str | None] = mapped_column(String(10), nullable=True)

    rota: Mapped[Rota] = relationship("Rota", back_populates="mudancas")

    # mantido por compatibilidade retroativa — prefira MudancaTipo
    TIPO_ADICAO = MudancaTipo.ADICAO
    TIPO_REMOCAO = MudancaTipo.REMOCAO
    TIPO_ALTERACAO = MudancaTipo.ALTERACAO
    TIPO_ALTERACAO_HORARIO = MudancaTipo.ALTERACAO_HORARIO

    def __repr__(self) -> str:
        return f"<MudancaHorario(id={self.id}, rota_id={self.rota_id}, tipo='{self.tipo}')>"
