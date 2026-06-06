"""Model de animal para adoção enviado por usuários."""

import json
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.timeutils import utcnow

from ..database import Base


class AnimalAdocao(Base):
    """Representa um animal cadastrado para adoção."""

    __tablename__ = "animais_adocao"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome_animal: Mapped[str] = mapped_column(String(100), nullable=False)
    descricao: Mapped[str] = mapped_column(String(1000), nullable=False)
    cidade: Mapped[str] = mapped_column(String(100), nullable=False)
    whatsapp: Mapped[str] = mapped_column(String(20), nullable=False)
    nome_responsavel: Mapped[str] = mapped_column(String(100), nullable=False)

    # JSON list of photo paths (up to 3)
    fotos_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    # Moderation
    aprovado: Mapped[bool] = mapped_column(Boolean, default=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)

    # Código de gestão (palavra para o usuário gerenciar seu post)
    codigo_gestao: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Rastreamento de remoção
    motivo_remocao: Mapped[str | None] = mapped_column(String(200), nullable=True)
    removido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    removido_por: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Security metadata
    ip_origem: Mapped[str | None] = mapped_column(String(45), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def fotos(self) -> list[str]:
        """Return list of photo paths."""
        try:
            return json.loads(self.fotos_json)
        except (json.JSONDecodeError, TypeError):
            return []

    @fotos.setter
    def fotos(self, value: list[str]):
        self.fotos_json = json.dumps(value)

    def __repr__(self) -> str:
        return f"<AnimalAdocao(id={self.id}, nome='{self.nome_animal}', aprovado={self.aprovado})>"
