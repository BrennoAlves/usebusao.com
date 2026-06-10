"""Schemas Pydantic para validação e serialização de empresas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class EmpresaBase(BaseModel):
    """Campos base compartilhados por criação e resposta."""

    nome: str = Field(..., min_length=1, max_length=255, description="Nome da empresa")
    slug: str = Field(
        ...,
        min_length=1,
        max_length=100,
        pattern=r"^[a-z0-9-]+$",
        description="Slug único da empresa",
    )
    site_url: str | None = Field(None, max_length=500, description="URL do site da empresa")
    ativa: bool = Field(True, description="Se a empresa está ativa")


class EmpresaCreate(EmpresaBase):
    """Payload de criação de nova empresa."""

    pass


class EmpresaUpdate(BaseModel):
    """Payload de atualização parcial de empresa."""

    nome: str | None = Field(None, min_length=1, max_length=255)
    site_url: str | None = Field(None, max_length=500)
    ativa: bool | None = None


class EmpresaResponse(EmpresaBase):
    """Resposta da API com dados da empresa."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ultima_atualizacao: datetime | None = None
    created_at: datetime
    updated_at: datetime


class EmpresaWithRotasCount(EmpresaResponse):
    """Resposta da API incluindo contagem de rotas ativas."""

    rotas_count: int = 0
