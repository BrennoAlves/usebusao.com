"""
API REST de rotas de ônibus.

Endpoints para buscar, listar, criar e atualizar rotas, consultar
horários agrupados por dia, mudanças recentes, próximos horários
em tempo real, e reportar problemas nas rotas.
"""

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.timeutils import agora_sp, utcnow

from ..constants import get_dia_nome
from ..database import get_db, remove_accents
from ..models import Empresa, Horario, MudancaHorario, ProblemaRota, Rota
from ..schemas.horario import HorarioPorDia
from ..schemas.mudanca_horario import MudancaResponse
from ..schemas.rota import RotaCreate, RotaDetalhada, RotaResponse, RotaUpdate
from ..services.envio_publico import (
    PoliticaEnvio,
    avaliar_envio,
    registrar_tentativa,
    sanitizar_texto,
)
from ..services.quadro_horarios import proximas_saidas
from ..services.slug_service import resolve_unique_route_slug
from ..utils.notificacoes import notificar_cc
from .admin.dependencias import require_api_auth

router = APIRouter()

# O reporte de problema chega por fetch de dentro da página da rota, sem token
# nem Turnstile: a única camada é o freio por IP. Ela basta porque o endpoint não
# publica nada — só enfileira para o painel e dispara uma notificação, que é
# justamente o que um bot poderia usar para inundar o dono.
POLITICA_PROBLEMA = PoliticaEnvio(escopo="problema", limite=3, janela=600)


class SugestaoBusca(BaseModel):
    id: int
    numero: str
    nome: str
    slug: str
    empresa_nome: str | None
    # tipo="rota" (default) ou "viacao"; href define o destino do clique.
    tipo: str = "rota"
    href: str | None = None
    empresa_slug: str | None = None


@router.get("/rotas/sugestoes", response_model=list[SugestaoBusca])
async def buscar_sugestoes(q: str = "", db: AsyncSession = Depends(get_db)):
    """Sugestões de autocomplete para rotas e viações."""
    if not q or len(q.strip()) < 1:
        return []

    from sqlalchemy import and_, or_

    # Split terms
    terms = q.strip().split()

    sugestoes: list[SugestaoBusca] = []

    # 1) Viações cujo nome casa com a busca inteira aparecem no topo, levando
    #    à lista de rotas já filtrada por aquela viação.
    q_clean = remove_accents(q.strip())
    empresa_query = (
        select(Empresa)
        .where(
            Empresa.ativa == True,
            func.unaccent(Empresa.nome).ilike(f"%{q_clean}%"),
        )
        .order_by(Empresa.nome)
        .limit(4)
    )
    empresas = (await db.execute(empresa_query)).scalars().all()
    if empresas:
        # Uma query agrupada para as contagens (evita N+1 no autocomplete).
        emp_ids = [e.id for e in empresas]
        contagem_rows = await db.execute(
            select(Rota.empresa_id, func.count(Rota.id))
            .where(Rota.empresa_id.in_(emp_ids), Rota.ativa == True)
            .group_by(Rota.empresa_id)
        )
        contagens = {emp_id: total for emp_id, total in contagem_rows.all()}
        for emp in empresas:
            sugestoes.append(
                SugestaoBusca(
                    id=emp.id,
                    numero="",
                    nome=emp.nome,
                    slug=emp.slug,
                    empresa_nome=f"{contagens.get(emp.id, 0)} rotas",
                    tipo="viacao",
                    href=f"/rotas?viacao={emp.slug}",
                    empresa_slug=emp.slug,
                )
            )

    # 2) Rotas que casam com todos os termos.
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

    sugestoes.extend(
        SugestaoBusca(
            id=rota.id,
            numero=rota.numero,
            nome=rota.nome,
            slug=rota.slug,
            empresa_nome=rota.empresa.nome if rota.empresa else None,
            tipo="rota",
            href=f"/rota/{rota.slug}",
            empresa_slug=rota.empresa.slug if rota.empresa else None,
        )
        for rota in rotas
    )
    return sugestoes


class ProximoHorario(BaseModel):
    """Response model for next schedules."""

    hora: str
    direcao: str
    minutos_restantes: int
    anterior: str | None = None
    anterior_minutos: int | None = None
    # Até 2 horários que saem depois do próximo (mesmo sentido).
    depois: list[str] = []
    # Quando o próximo é em outro dia: "amanhã", "seg", "sáb"... (None = hoje).
    dia_label: str | None = None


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
async def get_proximos_horarios(rota_id: int, db: AsyncSession = Depends(get_db)):
    """Próximas saídas de cada sentido da rota (usado pelo card de favoritos)."""
    rota = (await db.execute(select(Rota).where(Rota.id == rota_id))).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota nao encontrada")

    # Todos os horários da rota (todos os dias), para o cálculo poder rolar para
    # o próximo dia quando não houver mais saídas hoje.
    horarios = (await db.execute(select(Horario).where(Horario.rota_id == rota_id))).scalars().all()

    # Horários no banco são hora local; o naive no fuso da cidade é o que a
    # função de domínio espera (e não depende do relógio da VM, que roda em UTC).
    agora = agora_sp().replace(tzinfo=None)
    proximos = [ProximoHorario(**saida) for saida in proximas_saidas(horarios, agora)]

    return ProximosHorariosResponse(
        rota_id=rota.id,
        rota_numero=rota.numero,
        rota_nome=rota.nome,
        proximos=proximos,
        mensagem=None if proximos else "Sem horários cadastrados",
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

    client_ip = request.client.host if request.client else "unknown"
    if (await avaliar_envio(POLITICA_PROBLEMA, client_ip)).veredito == "limitado":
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

    texto_limpo = sanitizar_texto(texto)

    novo_problema = ProblemaRota(rota_id=rota_id, texto=texto_limpo, ip_origem=client_ip)

    db.add(novo_problema)
    await db.commit()

    registrar_tentativa(POLITICA_PROBLEMA, client_ip)

    await notificar_cc(f"Problema reportado na rota {rota.nome}.\n\n{texto_limpo}")

    return {"message": "Problema reportado com sucesso. Obrigado!"}
