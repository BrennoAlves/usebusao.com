"""Schema Pydantic para coleta de eventos de engajamento da pagina 404/jogo."""

from pydantic import BaseModel, Field


class Evento404Request(BaseModel):
    """Payload enviado pelo beacon do jogo da 404.

    A validacao de negocio (tipo conhecido, final_id na lista branca) e feita em
    estatisticas.registrar_evento_404; aqui so limitamos tamanho para evitar payloads abusivos.
    """

    tipo: str = Field(max_length=20)
    final_id: str | None = Field(default=None, max_length=50)
