"""Schemas Pydantic para serialização de mudanças de horário detectadas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class MudancaResponse(BaseModel):
    """Resposta da API com dados de uma mudança de horário."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    rota_id: int
    rota_nome: str | None = None
    rota_numero: str | None = None
    data: datetime
    tipo: str
    detalhes: str | None
    dia_semana: int | None
    hora_anterior: str | None
    hora_nova: str | None


class MudancaResumo(BaseModel):
    """Resumo agregado de mudanças por período."""

    total_mudancas: int
    adicoes: int
    remocoes: int
    alteracoes: int
    ultimas_mudancas: list[MudancaResponse]
