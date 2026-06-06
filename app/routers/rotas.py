"""
API REST de rotas de ônibus.

Endpoints para buscar, listar, criar e atualizar rotas, consultar
horários agrupados por dia, mudanças recentes, próximos horários
em tempo real, e reportar problemas nas rotas.
"""

import time
from datetime import datetime, timedelta
from datetime import time as dt_time
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.timeutils import utcnow

from ..constants import get_dia_nome
from ..database import get_db, remove_accents
from ..models import Empresa, Horario, MudancaHorario, ProblemaRota, Rota
from ..schemas.horario import HorarioPorDia
from ..schemas.mudanca_horario import MudancaResponse
from ..schemas.rota import RotaCreate, RotaDetalhada, RotaResponse, RotaUpdate
from ..services.slug_service import resolve_unique_route_slug
from ..utils.notificacoes import notificar_cc
from .admin.dependencias import require_api_auth

router = APIRouter()

# Fuso usado pelos horários (os horários no banco são horário local brasileiro)
TZ_SAO_PAULO = ZoneInfo("America/Sao_Paulo")

# Rate limiting em memória para report de problemas (anti-spam).
# O endpoint é público e dispara notificação, então precisa de freio por IP.
# {ip: [timestamps]}
_problema_attempts: dict[str, list[float]] = {}
PROBLEMA_MAX_ATTEMPTS = 3
PROBLEMA_WINDOW_SECONDS = 600  # 10 minutos


def _check_problema_rate_limit(ip: str) -> bool:
    """Retorna True se o IP ainda pode reportar dentro da janela de tempo."""
    agora = time.time()
    if ip in _problema_attempts:
        _problema_attempts[ip] = [
            t for t in _problema_attempts[ip] if agora - t < PROBLEMA_WINDOW_SECONDS
        ]
    if ip in _problema_attempts and len(_problema_attempts[ip]) >= PROBLEMA_MAX_ATTEMPTS:
        return False
    return True


def _record_problema_attempt(ip: str) -> None:
    """Registra um report bem-sucedido para fins de rate limiting."""
    _problema_attempts.setdefault(ip, []).append(time.time())


class SugestaoBusca(BaseModel):
    id: int
    numero: str
    nome: str
    slug: str
    empresa_nome: str | None


@router.get("/rotas/sugestoes", response_model=list[SugestaoBusca])
async def buscar_sugestoes(q: str = "", db: AsyncSession = Depends(get_db)):
    """Autocomplete suggestions for routes."""
    if not q or len(q.strip()) < 1:
        return []

    from sqlalchemy import and_, or_

    # Split terms
    terms = q.strip().split()

    # Base query
    query = (
        select(Rota)
        .join(Empresa, Rota.empresa_id == Empresa.id)
        .options(selectinload(Rota.empresa))
        .where(Rota.ativa == True)
    )

    # Filters
    filters = []
    for term in terms:
        # Normalize term
        term_clean = remove_accents(term)
        term_pattern = f"%{term_clean}%"

        term_filter = or_(
            func.unaccent(Rota.numero).ilike(term_pattern),
            func.unaccent(Rota.nome).ilike(term_pattern),
            func.unaccent(Empresa.nome).ilike(term_pattern),
        )
        filters.append(term_filter)

    if filters:
        query = query.where(and_(*filters))

    # Limit to 10 suggestions for relevance/speed
    query = query.order_by(Rota.numero).limit(10)

    result = await db.execute(query)
    rotas = result.scalars().all()

    return [
        SugestaoBusca(
            id=rota.id,
            numero=rota.numero,
            nome=rota.nome,
            slug=rota.slug,
            empresa_nome=rota.empresa.nome if rota.empresa else None,
        )
        for rota in rotas
    ]


class ProximoHorario(BaseModel):
    """Response model for next schedules."""

    hora: str
    direcao: str
    minutos_restantes: int
    anterior: str | None = None
    anterior_minutos: int | None = None


class ProximosHorariosResponse(BaseModel):
    """Response model for next schedules endpoint."""

    rota_id: int
    rota_numero: str
    rota_nome: str
    proximos: list[ProximoHorario]
    mensagem: str | None = None


# Helper functions
async def _get_rota_with_relations(db: AsyncSession, rota_id: int) -> Rota | None:
    """Fetch a route with eager loaded relationships."""
    query = (
        select(Rota)
        .options(selectinload(Rota.horarios), selectinload(Rota.empresa))
        .where(Rota.id == rota_id)
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def _has_recent_changes(db: AsyncSession, rota_id: int, days: int = 7) -> bool:
    """Check if a route has changes in the last N days."""
    cutoff = utcnow() - timedelta(days=days)
    query = select(func.count(MudancaHorario.id)).where(
        MudancaHorario.rota_id == rota_id, MudancaHorario.data >= cutoff
    )
    result = await db.execute(query)
    return (result.scalar() or 0) > 0


def _format_horarios(horarios: list[Horario]) -> list[dict[str, Any]]:
    """Format schedule list for API response."""
    return [
        {
            "id": h.id,
            "dia_semana": h.dia_semana,
            "hora": h.hora.strftime("%H:%M") if hasattr(h.hora, "strftime") else str(h.hora),
            "observacao": h.observacao,
        }
        for h in sorted(horarios, key=lambda h: (h.dia_semana, h.hora))
    ]


@router.get("/rotas/{rota_id}", response_model=RotaDetalhada)
async def get_rota(rota_id: int, db: AsyncSession = Depends(get_db)):
    """Get route details with schedules."""
    rota = await _get_rota_with_relations(db, rota_id)

    if not rota:
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    tem_mudancas = await _has_recent_changes(db, rota_id)
    horarios_list = _format_horarios(rota.horarios)

    return RotaDetalhada(
        id=rota.id,
        empresa_id=rota.empresa_id,
        slug=rota.slug,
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
        tem_mudancas_recentes=tem_mudancas,
    )


@router.get("/rotas/{rota_id}/horarios", response_model=list[HorarioPorDia])
async def get_rota_horarios(rota_id: int, db: AsyncSession = Depends(get_db)):
    """Get route schedules grouped by day."""
    # Verify route exists
    rota_query = select(Rota).where(Rota.id == rota_id)
    rota_result = await db.execute(rota_query)
    if not rota_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    # Get schedules
    query = (
        select(Horario).where(Horario.rota_id == rota_id).order_by(Horario.dia_semana, Horario.hora)
    )
    result = await db.execute(query)
    horarios = result.scalars().all()

    # Group by day
    horarios_por_dia: dict[int, list[str]] = {}
    for horario in horarios:
        if horario.dia_semana not in horarios_por_dia:
            horarios_por_dia[horario.dia_semana] = []
        hora_str = (
            horario.hora.strftime("%H:%M")
            if hasattr(horario.hora, "strftime")
            else str(horario.hora)
        )
        horarios_por_dia[horario.dia_semana].append(hora_str)

    return [
        HorarioPorDia(dia_semana=dia, dia_nome=get_dia_nome(dia), horarios=horas)
        for dia, horas in sorted(horarios_por_dia.items())
    ]


@router.get("/rotas/{rota_id}/mudancas", response_model=list[MudancaResponse])
async def get_rota_mudancas(
    rota_id: int,
    dias: int = Query(30, ge=1, le=90, description="Number of days to look back"),
    db: AsyncSession = Depends(get_db),
):
    """Get recent schedule changes for a route."""
    # Verify route exists
    rota_query = select(Rota).where(Rota.id == rota_id)
    rota_result = await db.execute(rota_query)
    rota = rota_result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    # Get changes
    since_date = utcnow() - timedelta(days=dias)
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
            hora_nova=m.hora_nova,
        )
        for m in mudancas
    ]


@router.post("/rotas", response_model=RotaResponse, status_code=201)
async def create_rota(
    rota_data: RotaCreate,
    db: AsyncSession = Depends(get_db),
    _auth: bool = Depends(require_api_auth),
):
    """Create a new route. Requires authentication."""
    # Verify empresa exists
    empresa_query = select(Empresa).where(Empresa.id == rota_data.empresa_id)
    empresa_result = await db.execute(empresa_query)
    empresa = empresa_result.scalar_one_or_none()
    if not empresa:
        raise HTTPException(status_code=400, detail="Empresa nao encontrada")

    slug = await resolve_unique_route_slug(
        db=db,
        numero=rota_data.numero,
        nome=rota_data.nome,
        empresa_slug=empresa.slug,
    )
    rota_payload = rota_data.model_dump()
    rota_payload["slug"] = slug

    rota = Rota(**rota_payload)
    db.add(rota)
    await db.commit()
    await db.refresh(rota)

    return RotaResponse.model_validate(rota)


@router.patch("/rotas/{rota_id}", response_model=RotaResponse)
async def update_rota(
    rota_id: int,
    rota_data: RotaUpdate,
    db: AsyncSession = Depends(get_db),
    _auth: bool = Depends(require_api_auth),
):
    """Update a route. Requires authentication."""
    query = select(Rota).where(Rota.id == rota_id)
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    update_data = rota_data.model_dump(exclude_unset=True)
    numero_novo = update_data.get("numero", rota.numero)
    nome_novo = update_data.get("nome", rota.nome)
    recalculate_slug = "numero" in update_data or "nome" in update_data

    for field, value in update_data.items():
        setattr(rota, field, value)

    if recalculate_slug:
        empresa_slug = (
            await db.execute(select(Empresa.slug).where(Empresa.id == rota.empresa_id))
        ).scalar_one_or_none()
        if not empresa_slug:
            raise HTTPException(status_code=400, detail="Empresa associada nao encontrada")

        rota.slug = await resolve_unique_route_slug(
            db=db,
            numero=numero_novo,
            nome=nome_novo,
            empresa_slug=empresa_slug,
            exclude_rota_id=rota.id,
        )

    await db.commit()
    await db.refresh(rota)

    return RotaResponse.model_validate(rota)


@router.get("/rotas/{rota_id}/proximos", response_model=ProximosHorariosResponse)
async def get_proximos_horarios(
    rota_id: int,
    limite: int = Query(3, ge=1, le=10, description="Number of upcoming schedules to return"),
    db: AsyncSession = Depends(get_db),
):
    """Get next upcoming schedules for a route."""
    # Get route
    rota_query = select(Rota).where(Rota.id == rota_id)
    rota_result = await db.execute(rota_query)
    rota = rota_result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    # Get current time and day of week.
    # Usa o fuso de São Paulo (não o relógio do servidor) para que o cálculo
    # de "próximo horário" funcione mesmo se a VM rodar em UTC. O .replace(tzinfo=None)
    # deixa o horário "naive" para comparar com os horários do banco (também naive).
    now = datetime.now(TZ_SAO_PAULO).replace(tzinfo=None)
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

    # Agrupar por observacao (sentido)
    horarios_por_sentido: dict[str, list[Horario]] = {}
    for h in horarios:
        direcao = (h.observacao or "—").strip()
        if direcao not in horarios_por_sentido:
            horarios_por_sentido[direcao] = []
        horarios_por_sentido[direcao].append(h)

    # Identificar direcoes principais (Top 2 com mais horarios, ou alfabeticamente)
    direcoes = sorted(horarios_por_sentido.keys())[:2]

    for direcao in direcoes:
        schedules = horarios_por_sentido[direcao]

        # Encontrar o próximo e o anterior horário para este sentido
        anterior_hora = None
        proximo_hora = None

        for horario in schedules:
            hora = horario.hora
            if isinstance(hora, str):
                hora = dt_time.fromisoformat(hora)

            if hora > current_time:
                proximo_hora = hora
                break
            anterior_hora = hora

        if proximo_hora:
            hora_datetime = datetime.combine(now.date(), proximo_hora)
            minutos = int((hora_datetime - now).total_seconds() / 60)

            anterior_str = None
            anterior_min = None
            if anterior_hora:
                anterior_str = anterior_hora.strftime("%H:%M")
                ant_datetime = datetime.combine(now.date(), anterior_hora)
                anterior_min = int((now - ant_datetime).total_seconds() / 60)

            proximos.append(
                ProximoHorario(
                    hora=proximo_hora.strftime("%H:%M"),
                    direcao=direcao,
                    minutos_restantes=minutos,
                    anterior=anterior_str,
                    anterior_minutos=anterior_min,
                )
            )

    # Sort by time
    proximos.sort(key=lambda x: x.minutos_restantes)

    mensagem = None
    if not proximos:
        mensagem = "Nao ha mais horarios para hoje"

    return ProximosHorariosResponse(
        rota_id=rota.id,
        rota_numero=rota.numero,
        rota_nome=rota.nome,
        proximos=proximos,
        mensagem=mensagem,
    )


class ProblemaCreate(BaseModel):
    texto: str


@router.post("/rotas/{rota_id}/problemas", status_code=201)
async def reportar_problema(
    rota_id: int,
    problema: ProblemaCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Report a problem with a route."""
    # Verify route exists
    query = select(Rota).where(Rota.id == rota_id)
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    # Rate limit por IP: o endpoint é público e dispara notificação, então
    # sem freio um bot poderia inundar o dono de notificações.
    client_ip = request.client.host if request.client else "unknown"
    if not _check_problema_rate_limit(client_ip):
        raise HTTPException(
            status_code=429,
            detail="Você já reportou problemas recentemente. Aguarde alguns minutos.",
        )

    # Validate length
    texto = problema.texto.strip()
    if len(texto) < 3:
        raise HTTPException(status_code=400, detail="Relato muito curto")
    if len(texto) > 500:
        raise HTTPException(status_code=400, detail="Relato muito longo (max 500 caracteres)")

    # Basic sanitation (strip HTML)
    import re

    texto_limpo = re.sub(r"<[^>]*>", "", texto)

    novo_problema = ProblemaRota(rota_id=rota_id, texto=texto_limpo, ip_origem=client_ip)

    db.add(novo_problema)
    await db.commit()

    _record_problema_attempt(client_ip)

    await notificar_cc(f"Problema reportado na rota {rota.nome}.\n\n{texto_limpo}")

    return {"message": "Problema reportado com sucesso. Obrigado!"}
