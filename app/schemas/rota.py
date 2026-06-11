"""Schemas Pydantic para validação e serialização de rotas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RotaBase(BaseModel):
    """Campos base compartilhados por criação e resposta."""

    numero: str = Field(..., min_length=1, max_length=50, description="Número da rota")
    nome: str = Field(..., min_length=1, max_length=255, description="Nome da rota")
    origem: str | None = Field(None, max_length=255, description="Ponto de origem")
    destino: str | None = Field(None, max_length=255, description="Ponto de destino")
    tipo: str | None = Field(
        None, max_length=50, description="Tipo da rota (urbano, intermunicipal, etc.)"
    )
    descricao: str | None = Field(None, description="Descrição da rota")
    ativa: bool = Field(True, description="Se a rota está ativa")


class RotaCreate(RotaBase):
    """Payload de criação de nova rota."""

    empresa_id: int = Field(..., description="ID da empresa")


class RotaUpdate(BaseModel):
    """Payload de atualização parcial de rota."""

    numero: str | None = Field(None, min_length=1, max_length=50)
    nome: str | None = Field(None, min_length=1, max_length=255)
    origem: str | None = None
    destino: str | None = None
    tipo: str | None = None
    descricao: str | None = None
    ativa: bool | None = None


class RotaResponse(RotaBase):
    """Resposta da API com dados da rota."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    empresa_id: int
    slug: str
    created_at: datetime
    updated_at: datetime


class HorarioSimples(BaseModel):
    """Horário resumido usado na listagem de rota detalhada."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    dia_semana: int
    hora: str
    observacao: str | None = None


class RotaDetalhada(RotaResponse):
    """Rota com horários e dados da empresa embutidos."""

    horarios: list[HorarioSimples] = []
    empresa_nome: str | None = None
    empresa_slug: str | None = None
    tem_mudancas_recentes: bool = False
