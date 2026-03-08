"""
Editor de horários do painel administrativo.

Endpoints para visualizar, editar, importar/exportar horários
de rotas, além da integração com o Gemini AI para edição via chat.
"""
import json
from datetime import datetime

from fastapi import APIRouter, Cookie, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...config import get_settings
from ...database import get_db
from ...models import Empresa, Rota, Horario
from ...services.diff import DiffService
from ...services.excel_service import ExcelService
from ...services.gemini_service import GeminiService
from .dependencias import ADMIN_PREFIX, templates, verify_session

settings = get_settings()
router = APIRouter()


def _group_horarios(horarios: list[Horario]) -> dict:
    """
    Agrupa horários por tipo de dia: úteis (0-4), sábado (5), domingo (6).

    Para dias úteis, desduplicamos usando dia_semana=0 como representativo,
    já que os horários são identicos de segunda a sexta.
    """
    groups: dict[str, list[dict]] = {"uteis": [], "sabado": [], "domingo": []}

    # Para úteis, desduplicar
    seen_uteis: set[str] = set()

    for h in sorted(horarios, key=lambda x: (x.dia_semana, x.hora)):
        hora_str = h.hora.strftime("%H:%M") if hasattr(h.hora, "strftime") else str(h.hora)
        entry = {
            "hora": hora_str,
            "observacao": h.observacao or "",
            "nota": h.nota or "",
        }

        if h.dia_semana <= 4:
            key = f"{hora_str}|{h.observacao or ''}|{h.nota or ''}"
            if key not in seen_uteis:
                seen_uteis.add(key)
                groups["uteis"].append(entry)
        elif h.dia_semana == 5:
            groups["sabado"].append(entry)
        elif h.dia_semana == 6:
            groups["domingo"].append(entry)

    return groups


def _expand_grouped_to_scraped(grouped: dict) -> list[dict]:
    """
    Expande horários agrupados de volta para entradas individuais HorarioScrapedData.

    Cada horário de dias úteis é expandido em 5 entradas (seg-sex).
    """
    result = []
    for entry in grouped.get("uteis", []):
        for dia in range(5):
            result.append({
                "dia_semana": dia,
                "hora": entry["hora"],
                "observacao": entry.get("observacao") or None,
                "nota": entry.get("nota") or None,
            })
    for entry in grouped.get("sabado", []):
        result.append({
            "dia_semana": 5,
            "hora": entry["hora"],
            "observacao": entry.get("observacao") or None,
            "nota": entry.get("nota") or None,
        })
    for entry in grouped.get("domingo", []):
        result.append({
            "dia_semana": 6,
            "hora": entry["hora"],
            "observacao": entry.get("observacao") or None,
            "nota": entry.get("nota") or None,
        })
    return result


# ============== PÁGINA DO EDITOR ==============


@router.get("/horarios", response_class=HTMLResponse)
async def admin_horarios_page(
    request: Request,
    empresa_id: int | None = None,
    rota_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Página do editor de horários com seleção de empresa e rota."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Carrega todas as empresas ativas para o dropdown
    empresas = (await db.execute(
        select(Empresa).where(Empresa.ativa == True).order_by(Empresa.nome)
    )).scalars().all()

    empresas_json = json.dumps([
        {"id": e.id, "nome": e.nome, "slug": e.slug}
        for e in empresas
    ], ensure_ascii=False)

    # Pré-carrega horários se rota_id fornecido
    horarios_json = "null"
    rota_info_json = "null"
    if rota_id:
        rota = (await db.execute(
            select(Rota).options(selectinload(Rota.empresa)).where(Rota.id == rota_id)
        )).scalar_one_or_none()
        if rota:
            horarios = (await db.execute(
                select(Horario).where(Horario.rota_id == rota_id)
            )).scalars().all()
            grouped = _group_horarios(list(horarios))
            horarios_json = json.dumps(grouped, ensure_ascii=False)
            rota_info_json = json.dumps({
                "id": rota.id,
                "numero": rota.numero,
                "nome": rota.nome,
                "empresa_nome": rota.empresa.nome,
            }, ensure_ascii=False)

    return templates.TemplateResponse(
        "admin/horarios.html",
        {
            "request": request,
            "page_title": "Editor de Horarios - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
            "empresas_json": empresas_json,
            "horarios_json": horarios_json,
            "rota_info_json": rota_info_json,
            "initial_empresa_id": empresa_id,
            "initial_rota_id": rota_id,
            "gemini_enabled": settings.gemini_enabled and bool(settings.gemini_api_key),
        }
    )


# ============== API ENDPOINTS ==============


@router.get("/api/rotas-by-empresa/{empresa_id}")
async def api_rotas_by_empresa(
    empresa_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Retorna rotas de uma empresa para o dropdown do editor."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    rotas = (await db.execute(
        select(Rota)
        .where(Rota.empresa_id == empresa_id)
        .order_by(Rota.numero, Rota.nome)
    )).scalars().all()

    return [
        {"id": r.id, "numero": r.numero, "nome": r.nome, "ativa": r.ativa}
        for r in rotas
    ]


@router.get("/api/horarios/{rota_id}")
async def api_get_horarios(
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Retorna horários de uma rota agrupados por tipo de dia."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    rota = (await db.execute(
        select(Rota).options(selectinload(Rota.empresa)).where(Rota.id == rota_id)
    )).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota not found")

    horarios = (await db.execute(
        select(Horario).where(Horario.rota_id == rota_id)
    )).scalars().all()

    grouped = _group_horarios(list(horarios))

    return {
        "rota": {
            "id": rota.id,
            "numero": rota.numero,
            "nome": rota.nome,
            "empresa_nome": rota.empresa.nome,
        },
        "horarios": grouped,
    }


@router.post("/api/horarios/{rota_id}/save")
async def api_save_horarios(
    rota_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Salva horários editados de uma rota."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    rota = (await db.execute(select(Rota).where(Rota.id == rota_id))).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota not found")

    body = await request.json()
    scraped_list = _expand_grouped_to_scraped(body)

    diff_service = DiffService(db)
    stats = await diff_service.compare_and_update_horarios(rota_id, scraped_list)

    # Auto-ativar rota se horários foram salvos
    if scraped_list and not rota.ativa:
        rota.ativa = True

    await db.commit()

    return {"success": True, "stats": stats}


@router.get("/api/horarios/{rota_id}/export")
async def api_export_horarios(
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Exporta horários de uma rota como arquivo XLSX."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    rota = (await db.execute(select(Rota).where(Rota.id == rota_id))).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota not found")

    horarios = (await db.execute(
        select(Horario).where(Horario.rota_id == rota_id)
    )).scalars().all()

    grouped = _group_horarios(list(horarios))

    excel_service = ExcelService()
    xlsx_bytes = excel_service.export_to_xlsx(grouped)

    filename = f"horarios_{rota.numero}_{datetime.utcnow().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.post("/api/horarios/{rota_id}/import")
async def api_import_horarios_preview(
    rota_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Importa XLSX e retorna preview/diff (não aplica mudanças)."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    if not file.filename or not file.filename.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Arquivo deve ser .xlsx")

    content = await file.read()
    if len(content) > 1_000_000:
        raise HTTPException(status_code=400, detail="Arquivo muito grande (max 1MB)")

    # Validação de magic bytes: XLSX é ZIP internamente (PK\x03\x04)
    if len(content) < 4 or content[:4] != b"PK\x03\x04":
        raise HTTPException(status_code=400, detail="Arquivo não é um XLSX válido")

    excel_service = ExcelService()
    try:
        proposed = excel_service.import_from_xlsx(content, max_rows=settings.max_xlsx_rows)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Busca horários atuais para diff
    horarios = (await db.execute(
        select(Horario).where(Horario.rota_id == rota_id)
    )).scalars().all()
    current = _group_horarios(list(horarios))

    diff = excel_service.compute_diff(current, proposed)

    return {"proposed": proposed, "diff": diff}


@router.post("/api/horarios/{rota_id}/import/confirm")
async def api_import_horarios_confirm(
    rota_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Confirma e aplica horários importados."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    rota = (await db.execute(select(Rota).where(Rota.id == rota_id))).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota not found")

    body = await request.json()
    scraped_list = _expand_grouped_to_scraped(body)

    diff_service = DiffService(db)
    stats = await diff_service.compare_and_update_horarios(rota_id, scraped_list)
    await db.commit()

    return {"success": True, "stats": stats}


@router.post("/api/gemini/horarios-chat")
async def api_gemini_horarios_chat(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Interface de chat com Gemini AI para edição de horários."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    body = await request.json()
    message = body.get("message", "").strip()
    current_schedule = body.get("current_schedule", {})
    history = body.get("history", [])

    if not message:
        raise HTTPException(status_code=400, detail="Mensagem vazia")

    gemini = GeminiService()
    result = await gemini.processar_edicao_horarios(
        schedule_data=current_schedule,
        user_message=message,
        history=history,
    )

    return {
        "response_text": result.get("explicacao", "Erro ao processar"),
        "modified_schedule": result.get("horarios"),
    }
