"""Schemas Pydantic para validação e serialização de empresas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class EmpresaBase(BaseModel):
    """Base schema for Empresa."""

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
    """Schema for creating a new Empresa."""

    pass


class EmpresaUpdate(BaseModel):
    """Schema for updating an Empresa."""

    nome: str | None = Field(None, min_length=1, max_length=255)
    site_url: str | None = Field(None, max_length=500)
    ativa: bool | None = None


class EmpresaResponse(EmpresaBase):
    """Schema for Empresa response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ultima_atualizacao: datetime | None = None
    created_at: datetime
    updated_at: datetime


class EmpresaWithRotasCount(EmpresaResponse):
    """Schema for Empresa with route count."""

    rotas_count: int = 0
