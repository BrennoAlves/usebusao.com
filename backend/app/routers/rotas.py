from datetime import datetime, timedelta, time as dt_time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..database import get_db
from ..models import Rota, Horario, MudancaHorario, Empresa
from ..schemas.rota import RotaResponse, RotaDetalhada, RotaCreate, RotaUpdate
from ..schemas.horario import HorarioResponse, HorarioPorDia
from ..schemas.mudanca_horario import MudancaResponse

router = APIRouter()


class ProximoHorario(BaseModel):
    """Response model for next schedules."""
    hora: str
    direcao: str
    minutos_restantes: int


class ProximosHorariosResponse(BaseModel):
    """Response model for next schedules endpoint."""
    rota_id: int
    rota_numero: str
    rota_nome: str
    proximos: list[ProximoHorario]
    mensagem: Optional[str] = None


@router.get("/rotas/{rota_id}", response_model=RotaDetalhada)
async def get_rota(
    rota_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get route details with schedules."""
    query = (
        select(Rota)
        .options(selectinload(Rota.horarios), selectinload(Rota.empresa))
        .where(Rota.id == rota_id)
    )
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    # Check for recent changes (last 7 days)
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    mudancas_query = select(func.count(MudancaHorario.id)).where(
        MudancaHorario.rota_id == rota_id,
        MudancaHorario.data >= seven_days_ago
    )
    mudancas_result = await db.execute(mudancas_query)
    tem_mudancas = (mudancas_result.scalar() or 0) > 0

    # Format horarios
    horarios_list = []
    for horario in sorted(rota.horarios, key=lambda h: (h.dia_semana, h.hora)):
        horarios_list.append({
            "id": horario.id,
            "dia_semana": horario.dia_semana,
            "hora": horario.hora.strftime("%H:%M") if hasattr(horario.hora, 'strftime') else str(horario.hora),
            "observacao": horario.observacao
        })

    return RotaDetalhada(
        id=rota.id,
        empresa_id=rota.empresa_id,
        numero=rota.numero,
        nome=rota.nome,
        origem=rota.origem,
        destino=rota.destino,
        tipo=rota.tipo,
        descricao=rota.descricao,
        ativa=rota.ativa,
        created_at=rota.created_at,
        updated_at=rota.updated_at,
        horarios=horarios_list,
        empresa_nome=rota.empresa.nome if rota.empresa else None,
        empresa_slug=rota.empresa.slug if rota.empresa else None,
        tem_mudancas_recentes=tem_mudancas
    )


@router.get("/rotas/{rota_id}/horarios", response_model=list[HorarioPorDia])
async def get_rota_horarios(
    rota_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get route schedules grouped by day."""
    # Verify route exists
    rota_query = select(Rota).where(Rota.id == rota_id)
    rota_result = await db.execute(rota_query)
    if not rota_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    # Get schedules
    query = select(Horario).where(Horario.rota_id == rota_id).order_by(Horario.dia_semana, Horario.hora)
    result = await db.execute(query)
    horarios = result.scalars().all()

    # Group by day
    dias_map = {
        0: "Segunda-feira",
        1: "Terça-feira",
        2: "Quarta-feira",
        3: "Quinta-feira",
        4: "Sexta-feira",
        5: "Sábado",
        6: "Domingo",
    }

    horarios_por_dia: dict[int, list[str]] = {}
    for horario in horarios:
        if horario.dia_semana not in horarios_por_dia:
            horarios_por_dia[horario.dia_semana] = []
        hora_str = horario.hora.strftime("%H:%M") if hasattr(horario.hora, 'strftime') else str(horario.hora)
        horarios_por_dia[horario.dia_semana].append(hora_str)

    return [
        HorarioPorDia(
            dia_semana=dia,
            dia_nome=dias_map.get(dia, "Desconhecido"),
            horarios=horas
        )
        for dia, horas in sorted(horarios_por_dia.items())
    ]


@router.get("/rotas/{rota_id}/mudancas", response_model=list[MudancaResponse])
async def get_rota_mudancas(
    rota_id: int,
    dias: int = Query(30, ge=1, le=90, description="Number of days to look back"),
    db: AsyncSession = Depends(get_db)
):
    """Get recent schedule changes for a route."""
    # Verify route exists
    rota_query = select(Rota).where(Rota.id == rota_id)
    rota_result = await db.execute(rota_query)
    rota = rota_result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    # Get changes
    since_date = datetime.utcnow() - timedelta(days=dias)
    query = (
        select(MudancaHorario)
        .where(MudancaHorario.rota_id == rota_id, MudancaHorario.data >= since_date)
        .order_by(MudancaHorario.data.desc())
    )
    result = await db.execute(query)
    mudancas = result.scalars().all()

    return [
        MudancaResponse(
            id=m.id,
            rota_id=m.rota_id,
            rota_nome=rota.nome,
            rota_numero=rota.numero,
            data=m.data,
            tipo=m.tipo,
            detalhes=m.detalhes,
            dia_semana=m.dia_semana,
            hora_anterior=m.hora_anterior,
            hora_nova=m.hora_nova
        )
        for m in mudancas
    ]


@router.post("/rotas", response_model=RotaResponse, status_code=201)
async def create_rota(
    rota_data: RotaCreate,
    db: AsyncSession = Depends(get_db)
):
    """Create a new route."""
    # Verify empresa exists
    empresa_query = select(Empresa).where(Empresa.id == rota_data.empresa_id)
    empresa_result = await db.execute(empresa_query)
    if not empresa_result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Empresa não encontrada")

    rota = Rota(**rota_data.model_dump())
    db.add(rota)
    await db.commit()
    await db.refresh(rota)

    return RotaResponse.model_validate(rota)


@router.patch("/rotas/{rota_id}", response_model=RotaResponse)
async def update_rota(
    rota_id: int,
    rota_data: RotaUpdate,
    db: AsyncSession = Depends(get_db)
):
    """Update a route."""
    query = select(Rota).where(Rota.id == rota_id)
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    update_data = rota_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(rota, field, value)

    await db.commit()
    await db.refresh(rota)

    return RotaResponse.model_validate(rota)


@router.get("/rotas/{rota_id}/proximos", response_model=ProximosHorariosResponse)
async def get_proximos_horarios(
    rota_id: int,
    limite: int = Query(3, ge=1, le=10, description="Number of upcoming schedules to return"),
    db: AsyncSession = Depends(get_db)
):
    """Get next upcoming schedules for a route."""
    # Get route
    rota_query = select(Rota).where(Rota.id == rota_id)
    rota_result = await db.execute(rota_query)
    rota = rota_result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    # Get current time and day of week
    now = datetime.now()
    current_time = now.time()
    current_weekday = now.weekday()  # 0=Monday, 6=Sunday

    # Get schedules for today
    query = (
        select(Horario)
        .where(Horario.rota_id == rota_id, Horario.dia_semana == current_weekday)
        .order_by(Horario.hora)
    )
    result = await db.execute(query)
    horarios = result.scalars().all()

    proximos = []
    for horario in horarios:
        hora = horario.hora
        if isinstance(hora, str):
            hora = dt_time.fromisoformat(hora)

        if hora > current_time:
            # Calculate minutes until this schedule
            hora_datetime = datetime.combine(now.date(), hora)
            minutos = int((hora_datetime - now).total_seconds() / 60)

            direcao = horario.observacao or "—"

            proximos.append(ProximoHorario(
                hora=hora.strftime("%H:%M"),
                direcao=direcao,
                minutos_restantes=minutos
            ))

            if len(proximos) >= limite:
                break

    mensagem = None
    if not proximos:
        mensagem = "Não há mais horários para hoje"

    return ProximosHorariosResponse(
        rota_id=rota.id,
        rota_numero=rota.numero,
        rota_nome=rota.nome,
        proximos=proximos,
        mensagem=mensagem
    )
