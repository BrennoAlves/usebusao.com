"""
API REST de empresas de ônibus.

Endpoints para listar, buscar, criar e atualizar empresas,
incluindo contagem de rotas ativas por empresa.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..database import get_db
from ..models import Empresa, Rota
from ..schemas import EmpresaResponse, EmpresaCreate, EmpresaUpdate, EmpresaWithRotasCount
from ..schemas.rota import RotaResponse
from .admin.dependencias import require_api_auth

router = APIRouter()


async def _get_rotas_count(db: AsyncSession, empresa_id: int) -> int:
    """Count active routes for a company."""
    count_query = select(func.count(Rota.id)).where(
        Rota.empresa_id == empresa_id,
        Rota.ativa == True
    )
    count_result = await db.execute(count_query)
    return count_result.scalar() or 0


@router.get("/empresas", response_model=list[EmpresaWithRotasCount])
async def list_empresas(
    ativa: bool | None = Query(None, description="Filter by active status"),
    db: AsyncSession = Depends(get_db)
):
    """List all companies with route count."""
    # Subquery for route counts
    rotas_count_subq = (
        select(Rota.empresa_id, func.count(Rota.id).label("rotas_count"))
        .where(Rota.ativa == True)
        .group_by(Rota.empresa_id)
        .subquery()
    )

    # Main query with LEFT JOIN to get counts in a single query
    query = (
        select(Empresa, func.coalesce(rotas_count_subq.c.rotas_count, 0).label("rotas_count"))
        .outerjoin(rotas_count_subq, Empresa.id == rotas_count_subq.c.empresa_id)
    )

    if ativa is not None:
        query = query.where(Empresa.ativa == ativa)

    query = query.order_by(Empresa.nome)
    result = await db.execute(query)
    rows = result.all()

    # Build response
    empresas_with_counts = []
    for empresa, rotas_count in rows:
        empresa_dict = EmpresaResponse.model_validate(empresa).model_dump()
        empresa_dict["rotas_count"] = rotas_count
        empresas_with_counts.append(EmpresaWithRotasCount(**empresa_dict))

    return empresas_with_counts


@router.get("/empresas/{slug}", response_model=EmpresaWithRotasCount)
async def get_empresa(
    slug: str,
    db: AsyncSession = Depends(get_db)
):
    """Get a company by slug."""
    query = select(Empresa).where(Empresa.slug == slug)
    result = await db.execute(query)
    empresa = result.scalar_one_or_none()

    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa nao encontrada")

    rotas_count = await _get_rotas_count(db, empresa.id)

    empresa_dict = EmpresaResponse.model_validate(empresa).model_dump()
    empresa_dict["rotas_count"] = rotas_count

    return EmpresaWithRotasCount(**empresa_dict)


@router.get("/empresas/{slug}/rotas", response_model=list[RotaResponse])
async def list_empresa_rotas(
    slug: str,
    ativa: bool | None = Query(None, description="Filter by active status"),
    tipo: str | None = Query(None, description="Filter by route type"),
    db: AsyncSession = Depends(get_db)
):
    """List all routes for a company."""
    # First get the empresa
    empresa_query = select(Empresa).where(Empresa.slug == slug)
    empresa_result = await db.execute(empresa_query)
    empresa = empresa_result.scalar_one_or_none()

    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")

    # Get routes
    query = select(Rota).where(Rota.empresa_id == empresa.id)

    if ativa is not None:
        query = query.where(Rota.ativa == ativa)
    if tipo is not None:
        query = query.where(Rota.tipo == tipo)

    query = query.order_by(Rota.numero)
    result = await db.execute(query)
    rotas = result.scalars().all()

    return [RotaResponse.model_validate(rota) for rota in rotas]


@router.post("/empresas", response_model=EmpresaResponse, status_code=201)
async def create_empresa(
    empresa_data: EmpresaCreate,
    db: AsyncSession = Depends(get_db),
    _auth: bool = Depends(require_api_auth)
):
    """Create a new company. Requires authentication."""
    # Check if slug already exists
    existing = await db.execute(
        select(Empresa).where(Empresa.slug == empresa_data.slug)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Slug já existe")

    empresa = Empresa(**empresa_data.model_dump())
    db.add(empresa)
    await db.commit()
    await db.refresh(empresa)

    return EmpresaResponse.model_validate(empresa)


@router.patch("/empresas/{slug}", response_model=EmpresaResponse)
async def update_empresa(
    slug: str,
    empresa_data: EmpresaUpdate,
    db: AsyncSession = Depends(get_db),
    _auth: bool = Depends(require_api_auth)
):
    """Update a company. Requires authentication."""
    query = select(Empresa).where(Empresa.slug == slug)
    result = await db.execute(query)
    empresa = result.scalar_one_or_none()

    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")

    update_data = empresa_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(empresa, field, value)

    await db.commit()
    await db.refresh(empresa)

    return EmpresaResponse.model_validate(empresa)
