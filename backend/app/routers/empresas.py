from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..database import get_db
from ..models import Empresa, Rota
from ..schemas import EmpresaResponse, EmpresaCreate, EmpresaUpdate, EmpresaWithRotasCount
from ..schemas.rota import RotaResponse

router = APIRouter()


@router.get("/empresas", response_model=list[EmpresaWithRotasCount])
async def list_empresas(
    ativa: bool | None = Query(None, description="Filter by active status"),
    db: AsyncSession = Depends(get_db)
):
    """List all companies with route count."""
    query = select(Empresa)

    if ativa is not None:
        query = query.where(Empresa.ativa == ativa)

    query = query.order_by(Empresa.nome)
    result = await db.execute(query)
    empresas = result.scalars().all()

    # Get route counts
    empresas_with_counts = []
    for empresa in empresas:
        count_query = select(func.count(Rota.id)).where(
            Rota.empresa_id == empresa.id,
            Rota.ativa == True
        )
        count_result = await db.execute(count_query)
        rotas_count = count_result.scalar() or 0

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
        raise HTTPException(status_code=404, detail="Empresa não encontrada")

    # Get route count
    count_query = select(func.count(Rota.id)).where(
        Rota.empresa_id == empresa.id,
        Rota.ativa == True
    )
    count_result = await db.execute(count_query)
    rotas_count = count_result.scalar() or 0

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
    db: AsyncSession = Depends(get_db)
):
    """Create a new company."""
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
    db: AsyncSession = Depends(get_db)
):
    """Update a company."""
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
