"""Model de recado/mensagem enviada por usuários via formulário de contato."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.timeutils import utcnow

from ..database import Base


class Recado(Base):
    """
    Representa uma mensagem de contato enviada pelo usuário.
    """

    __tablename__ = "recados"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mensagem: Mapped[str] = mapped_column(String(2000), nullable=False)

    # Imagem opcional enviada pelo usuário
    imagem_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Metadados de segurança
    ip_origem: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Status
    lido: Mapped[bool] = mapped_column(Boolean, default=False)
    arquivado: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def __repr__(self) -> str:
        return f"<Recado(id={self.id}, nome='{self.nome}', lido={self.lido})>"
