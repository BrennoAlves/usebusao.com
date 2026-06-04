"""Schemas Pydantic para validação e serialização de rotas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RotaBase(BaseModel):
    """Base schema for Rota."""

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
    """Schema for creating a new Rota."""

    empresa_id: int = Field(..., description="ID da empresa")


class RotaUpdate(BaseModel):
    """Schema for updating a Rota."""

    numero: str | None = Field(None, min_length=1, max_length=50)
    nome: str | None = Field(None, min_length=1, max_length=255)
    origem: str | None = None
    destino: str | None = None
    tipo: str | None = None
    descricao: str | None = None
    ativa: bool | None = None


class RotaResponse(RotaBase):
    """Schema for Rota response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    empresa_id: int
    slug: str
    created_at: datetime
    updated_at: datetime


class HorarioSimples(BaseModel):
    """Simple schema for schedule times in route details."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    dia_semana: int
    hora: str
    observacao: str | None = None


class RotaDetalhada(RotaResponse):
    """Schema for detailed route with schedules."""

    horarios: list[HorarioSimples] = []
    empresa_nome: str | None = None
    empresa_slug: str | None = None
    tem_mudancas_recentes: bool = False
