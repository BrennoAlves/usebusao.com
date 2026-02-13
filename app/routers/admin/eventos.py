"""
Gerenciamento de eventos especiais (horários de Carnaval, Natal, etc.).

CRUD de eventos e horários especiais por rota, com entrada manual
de horários pelo painel administrativo.
"""
import json
from datetime import date, time

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Empresa, Rota, EventoEspecial, HorarioEspecial, EventoRota
from .dependencias import ADMIN_PREFIX, templates, verify_session, require_api_auth

router = APIRouter()


def _parse_hora_or_400(hora_raw: str, campo: str) -> time:
    """Valida e converte HH:MM para time; lança 400 em caso inválido."""
    try:
        return time.fromisoformat(hora_raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Hora inválida em {campo}: '{hora_raw}'. Use HH:MM entre 00:00 e 23:59.",
        ) from exc


def _direcoes_rota(rota: Rota) -> list[str]:
    """Retorna os dois sentidos válidos da rota para uso em horários especiais."""
    origem = (rota.origem or "").strip()
    destino = (rota.destino or "").strip()

    dir1 = f"Saída {origem}" if origem else "Direção 1"
    dir2 = f"Saída {destino}" if destino else "Direção 2"
    return [dir1, dir2]


# ============== PÁGINAS ==============


@router.get("/eventos", response_class=HTMLResponse)
async def admin_eventos_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Lista de todos os eventos especiais."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Busca eventos com contagem de rotas associadas
    eventos_query = (
        select(
            EventoEspecial,
            func.count(func.distinct(EventoRota.rota_id)).label("rotas_count"),
            func.count(HorarioEspecial.id).label("horarios_count"),
        )
        .outerjoin(EventoRota, EventoRota.evento_id == EventoEspecial.id)
        .outerjoin(HorarioEspecial, HorarioEspecial.evento_id == EventoEspecial.id)
        .group_by(EventoEspecial.id)
        .order_by(EventoEspecial.data_inicio.desc())
    )
    result = await db.execute(eventos_query)
    rows = result.all()

    eventos_data = []
    for evento, rotas_count, horarios_count in rows:
        eventos_data.append({
            "evento": evento,
            "rotas_count": rotas_count,
            "horarios_count": horarios_count,
        })

    return templates.TemplateResponse(
        "admin/eventos.html",
        {
            "request": request,
            "page_title": "Horários Especiais - Admin",
            "admin_prefix": ADMIN_PREFIX,
            "eventos": eventos_data,
        }
    )


@router.get("/eventos/novo", response_class=HTMLResponse)
async def admin_evento_novo_page(
    request: Request,
    admin_token: str | None = Cookie(None),
):
    """Formulário de criação de evento."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    return templates.TemplateResponse(
        "admin/evento_form.html",
        {
            "request": request,
            "page_title": "Novo Evento Especial - Admin",
            "admin_prefix": ADMIN_PREFIX,
            "evento": None,
        }
    )


@router.get("/eventos/{evento_id}", response_class=HTMLResponse)
async def admin_evento_detalhe_page(
    request: Request,
    evento_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Detalhe do evento com gerenciamento de rotas e horários."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    evento = (await db.execute(
        select(EventoEspecial).where(EventoEspecial.id == evento_id)
    )).scalar_one_or_none()

    if not evento:
        raise HTTPException(status_code=404, detail="Evento não encontrado")

    # Busca rotas associadas via EventoRota
    rotas_query = (
        select(
            Rota,
            Empresa.nome.label("empresa_nome"),
            func.count(HorarioEspecial.id).label("horarios_count"),
        )
        .join(EventoRota, EventoRota.rota_id == Rota.id)
        .join(Empresa, Rota.empresa_id == Empresa.id)
        .outerjoin(HorarioEspecial, (HorarioEspecial.rota_id == Rota.id) & (HorarioEspecial.evento_id == evento_id))
        .where(EventoRota.evento_id == evento_id)
        .group_by(Rota.id, Empresa.nome, EventoRota.created_at)
        .order_by(EventoRota.created_at.desc())  # Ordem de adição
    )
    rotas_result = await db.execute(rotas_query)
    rotas_data = [
        {"rota": rota, "empresa_nome": empresa_nome, "horarios_count": count}
        for rota, empresa_nome, count in rotas_result.all()
    ]

    # Empresas para dropdown de seleção de rota
    empresas = (await db.execute(
        select(Empresa).where(Empresa.ativa == True).order_by(Empresa.nome)
    )).scalars().all()

    empresas_json = json.dumps([
        {"id": e.id, "nome": e.nome}
        for e in empresas
    ], ensure_ascii=False)

    return templates.TemplateResponse(
        "admin/evento_detalhe.html",
        {
            "request": request,
            "page_title": f"{evento.nome} - Admin",
            "admin_prefix": ADMIN_PREFIX,
            "evento": evento,
            "rotas_associadas": rotas_data,
            "empresas_json": empresas_json,
        }
    )


@router.get("/eventos/{evento_id}/editar", response_class=HTMLResponse)
async def admin_evento_editar_page(
    request: Request,
    evento_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Formulário de edição de evento."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    evento = (await db.execute(
        select(EventoEspecial).where(EventoEspecial.id == evento_id)
    )).scalar_one_or_none()

    if not evento:
        raise HTTPException(status_code=404, detail="Evento não encontrado")

    return templates.TemplateResponse(
        "admin/evento_form.html",
        {
            "request": request,
            "page_title": f"Editar {evento.nome} - Admin",
            "admin_prefix": ADMIN_PREFIX,
            "evento": evento,
        }
    )


# ============== API ENDPOINTS ==============


@router.post("/api/eventos")
async def api_criar_evento(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth=Depends(require_api_auth),
):
    """Cria um novo evento especial."""
    data = await request.json()

    evento = EventoEspecial(
        nome=data["nome"],
        tema=data.get("tema", "default"),
        data_inicio=date.fromisoformat(data["data_inicio"]),
        data_fim=date.fromisoformat(data["data_fim"]),
        descricao=data.get("descricao") or None,
        ativo=data.get("ativo", True),
    )
    db.add(evento)
    await db.commit()
    await db.refresh(evento)

    return {"id": evento.id, "nome": evento.nome}


@router.put("/api/eventos/{evento_id}")
async def api_editar_evento(
    evento_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth=Depends(require_api_auth),
):
    """Atualiza metadados de um evento."""
    evento = (await db.execute(
        select(EventoEspecial).where(EventoEspecial.id == evento_id)
    )).scalar_one_or_none()

    if not evento:
        raise HTTPException(status_code=404, detail="Evento não encontrado")

    data = await request.json()
    if "nome" in data:
        evento.nome = data["nome"]
    if "tema" in data:
        evento.tema = data["tema"]
    if "data_inicio" in data:
        evento.data_inicio = date.fromisoformat(data["data_inicio"])
    if "data_fim" in data:
        evento.data_fim = date.fromisoformat(data["data_fim"])
    if "descricao" in data:
        evento.descricao = data["descricao"] or None
    if "ativo" in data:
        evento.ativo = data["ativo"]

    await db.commit()
    return {"ok": True}


@router.delete("/api/eventos/{evento_id}")
async def api_excluir_evento(
    evento_id: int,
    db: AsyncSession = Depends(get_db),
    _auth=Depends(require_api_auth),
):
    """Exclui um evento e todos os horários associados (cascade)."""
    evento = (await db.execute(
        select(EventoEspecial).where(EventoEspecial.id == evento_id)
    )).scalar_one_or_none()

    if not evento:
        raise HTTPException(status_code=404, detail="Evento não encontrado")

    await db.delete(evento)
    await db.commit()
    return {"ok": True}


@router.get("/api/eventos/{evento_id}/rotas/{rota_id}/horarios")
async def api_get_horarios_especiais(
    evento_id: int,
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Retorna horários especiais de uma rota num evento (lista única para todo o evento)."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    horarios = (await db.execute(
        select(HorarioEspecial).where(
            HorarioEspecial.evento_id == evento_id,
            HorarioEspecial.rota_id == rota_id,
        ).order_by(HorarioEspecial.dia_semana, HorarioEspecial.hora)
    )).scalars().all()

    # Evento especial usa uma lista única para todos os dias do evento.
    todos: list[dict] = []
    seen: set[str] = set()

    for h in horarios:
        hora_str = h.hora.strftime("%H:%M") if hasattr(h.hora, "strftime") else str(h.hora)[:5]
        key = f"{hora_str}|{h.observacao or ''}|{h.nota or ''}"
        if key in seen:
            continue
        seen.add(key)
        todos.append({
            "hora": hora_str,
            "observacao": h.observacao or "",
            "nota": h.nota or "",
        })

    return {"todos": todos}


@router.post("/api/eventos/{evento_id}/rotas/{rota_id}/horarios")
async def api_salvar_horarios_especiais(
    evento_id: int,
    rota_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth=Depends(require_api_auth),
):
    """
    Salva (substitui) horários especiais de uma rota num evento.

    Espera JSON no formato:
    {
        "todos": [{"hora": "06:30", "observacao": "...", "nota": "..."}]
    }

    Compatibilidade legada: também aceita uteis/sabado/domingo e unifica em "todos".
    """
    # Verifica que evento e rota existem
    evento = (await db.execute(
        select(EventoEspecial).where(EventoEspecial.id == evento_id)
    )).scalar_one_or_none()
    if not evento:
        raise HTTPException(status_code=404, detail="Evento não encontrado")

    rota = (await db.execute(
        select(Rota).where(Rota.id == rota_id)
    )).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    data = await request.json()

    # Remove horários antigos desta rota neste evento
    await db.execute(
        delete(HorarioEspecial).where(
            HorarioEspecial.evento_id == evento_id,
            HorarioEspecial.rota_id == rota_id,
        )
    )

    # Converte payload para lista única "todos" (novo padrão)
    todos_entries = data.get("todos")
    if todos_entries is None:
        # Compatibilidade com payload antigo (3 períodos)
        todos_entries = []
        for key in ("uteis", "sabado", "domingo"):
            todos_entries.extend(data.get(key, []))
    if not isinstance(todos_entries, list):
        raise HTTPException(status_code=400, detail="Formato inválido: 'todos' deve ser uma lista.")

    # Insere novos horários (1 registro representa todos os dias do evento)
    novos = []
    seen: set[str] = set()
    for i, entry in enumerate(todos_entries):
        if not isinstance(entry, dict):
            continue
        hora = str(entry.get("hora", "")).strip()
        if not hora:
            continue
        hora_time = _parse_hora_or_400(hora, f"todos[{i}]")
        observacao_raw = str(entry.get("observacao", "")).strip()
        direcoes_validas = _direcoes_rota(rota)
        if not observacao_raw:
            raise HTTPException(
                status_code=400,
                detail=f"Direção obrigatória em todos[{i}]. Selecione um sentido da rota.",
            )
        if observacao_raw not in direcoes_validas:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Direção inválida em todos[{i}]: '{observacao_raw}'. "
                    f"Use apenas: {direcoes_validas[0]} ou {direcoes_validas[1]}."
                ),
            )
        observacao = observacao_raw
        nota = str(entry.get("nota", "")).strip() or None

        key = f"{hora}|{observacao or ''}|{nota or ''}"
        if key in seen:
            continue
        seen.add(key)

        novos.append(HorarioEspecial(
            evento_id=evento_id,
            rota_id=rota_id,
            dia_semana=0,
            hora=hora_time,
            observacao=observacao,
            nota=nota,
        ))

    db.add_all(novos)
    await db.commit()

    return {"ok": True, "horarios_count": len(novos)}


@router.post("/api/eventos/{evento_id}/rotas")
async def api_associar_rota(
    evento_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth=Depends(require_api_auth),
):
    """Associa uma rota a um evento (cria EventoRota)."""
    data = await request.json()
    rota_id = int(data.get("rota_id"))

    # Verifica duplicidade
    existente = (await db.execute(
        select(EventoRota).where(
            EventoRota.evento_id == evento_id,
            EventoRota.rota_id == rota_id
        )
    )).scalar_one_or_none()

    if existente:
        return {"ok": True, "msg": "Já associada"}

    # Cria associação
    assoc = EventoRota(evento_id=evento_id, rota_id=rota_id)
    db.add(assoc)
    await db.commit()

    return {"ok": True}


@router.delete("/api/eventos/{evento_id}/rotas/{rota_id}")
async def api_remover_rota_evento(
    evento_id: int,
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    _auth=Depends(require_api_auth),
):
    """Remove a associação de uma rota com um evento e seus horários."""
    # Exclui horários primeiro
    await db.execute(
        delete(HorarioEspecial).where(
            HorarioEspecial.evento_id == evento_id,
            HorarioEspecial.rota_id == rota_id,
        )
    )
    # Exclui associação
    await db.execute(
        delete(EventoRota).where(
            EventoRota.evento_id == evento_id,
            EventoRota.rota_id == rota_id,
        )
    )
    await db.commit()
    return {"ok": True}
