"""Schemas Pydantic para serialização de logs de execução."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class LogResponse(BaseModel):
    """Schema for execution log response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    empresa_id: int | None
    empresa_nome: str | None = None
    status: str
    operacao: str
    detalhes: str | None
    duracao_segundos: float | None
    rotas_atualizadas: int | None
    horarios_atualizados: int | None


class LogStats(BaseModel):
    """Schema for log statistics."""

    total_execucoes: int
    execucoes_sucesso: int
    execucoes_erro: int
    ultima_execucao: datetime | None
    tempo_medio_segundos: float | None
