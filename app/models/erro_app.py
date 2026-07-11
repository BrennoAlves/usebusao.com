"""Model do log de erros da aplicação (falhas silenciosas visíveis no admin)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.timeutils import utcnow

from ..database import Base


class ErroApp(Base):
    """Erro/falha silenciosa da aplicação, agrupado por contexto + mensagem.

    Registros repetidos do mesmo (contexto, mensagem) ainda não resolvidos são
    agregados num só (incrementa ``ocorrencias`` e atualiza ``ultima_em``) para o
    log não virar ruído. Serve à correção proativa — o admin vê o que está
    falhando em silêncio sem depender de alguém relatar.
    """

    __tablename__ = "erros_app"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Onde ocorreu (ex.: "contato", "turnstile", "notificar_cc").
    contexto: Mapped[str] = mapped_column(String(80), index=True)
    # Resumo estável do erro (sem dados variáveis como IP — esses vão em detalhes).
    mensagem: Mapped[str] = mapped_column(String(300))
    # Traceback, contexto extra ou JSON com o último caso observado.
    detalhes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocorrencias: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    criada_em: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False, index=True
    )
    ultima_em: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False, index=True
    )
    resolvido: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)

    def __repr__(self) -> str:
        return f"<ErroApp(contexto={self.contexto!r}, ocorrencias={self.ocorrencias})>"
