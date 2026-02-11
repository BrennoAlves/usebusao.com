import csv
import io
import json
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Query, Form, Cookie, UploadFile, File, Body
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database import get_db
from ..models import Empresa, Rota, Horario, LogExecucao, MudancaHorario, ProblemaRota
from ..services.scheduler import trigger_manual_scraping, get_scheduler
from ..services.estatisticas import EstatisticasService
from ..services.diff import DiffService
from ..services.gemini_service import GeminiService
from ..services.excel_service import ExcelService



router = APIRouter()
settings = get_settings()

# Obscure admin prefix (must match main.py)
ADMIN_PREFIX = "/adoado"

# Setup templates
import time as _time
app_path = Path(__file__).parent.parent
templates = Jinja2Templates(directory=app_path / "templates")
templates.env.globals["cache_v"] = str(int(_time.time()))

# Simple session store (in production, use Redis or database)
_admin_sessions: dict[str, datetime] = {}

# Login rate limiting: {ip: [timestamps]}
_login_attempts: dict[str, list[float]] = {}
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 900  # 15 minutes


def check_login_rate_limit(ip: str) -> bool:
    """Check if IP is rate limited for login attempts. Returns True if allowed."""
    current_time = time.time()

    # Clean old attempts
    if ip in _login_attempts:
        _login_attempts[ip] = [
            t for t in _login_attempts[ip]
            if current_time - t < LOGIN_WINDOW_SECONDS
        ]

    # Check limit
    if ip in _login_attempts and len(_login_attempts[ip]) >= LOGIN_MAX_ATTEMPTS:
        return False

    return True


def record_login_attempt(ip: str):
    """Record a failed login attempt."""
    if ip not in _login_attempts:
        _login_attempts[ip] = []
    _login_attempts[ip].append(time.time())


def clear_login_attempts(ip: str):
    """Clear login attempts after successful login."""
    if ip in _login_attempts:
        del _login_attempts[ip]


def create_session() -> str:
    """Create a new admin session."""
    token = secrets.token_urlsafe(32)
    _admin_sessions[token] = datetime.utcnow() + timedelta(hours=24)
    return token


def verify_session(token: str | None) -> bool:
    """Verify if session is valid."""
    if not token or token not in _admin_sessions:
        return False
    if datetime.utcnow() > _admin_sessions[token]:
        del _admin_sessions[token]
        return False
    return True


async def get_admin_session(admin_token: str | None = Cookie(None)):
    """Dependency to check admin session."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return True


async def require_api_auth(
    request: Request,
    admin_token: str | None = Cookie(None)
):
    """
    Dependency for API write operations.
    Accepts either:
    - Valid admin session cookie (for browser/dashboard)
    - X-API-Key header (for programmatic access)
    """
    # Check session cookie first
    if verify_session(admin_token):
        return True

    # Check X-API-Key header
    api_key = request.headers.get("X-API-Key")
    if api_key and api_key == settings.admin_api_key:
        return True

    raise HTTPException(status_code=401, detail="Not authenticated")


# ============== LOGIN ==============

@router.get("/login", response_class=HTMLResponse)
async def admin_login_page(request: Request, error: str = ""):
    """Admin login page."""
    return templates.TemplateResponse(
        "admin/login.html",
        {
            "request": request,
            "error": error,
            "page_title": "Login - usebusao.com",
            "admin_prefix": ADMIN_PREFIX
        }
    )


@router.post("/login")
async def admin_login(request: Request, passkey: str = Form(...)):
    """Process admin login with rate limiting."""
    client_ip = request.client.host if request.client else "unknown"

    # Check rate limit
    if not check_login_rate_limit(client_ip):
        return RedirectResponse(
            url=f"{ADMIN_PREFIX}/login?error=Muitas tentativas. Aguarde 15 minutos.",
            status_code=303
        )

    if passkey == settings.admin_api_key:
        # Bloqueia login se admin key é o valor padrão em produção
        if settings.admin_api_key == "change-me-in-production" and not settings.debug:
            return RedirectResponse(
                url=f"{ADMIN_PREFIX}/login?error=Admin não configurado. Defina ADMIN_API_KEY no .env.",
                status_code=303
            )
        clear_login_attempts(client_ip)
        token = create_session()
        response = RedirectResponse(url=f"{ADMIN_PREFIX}/", status_code=303)
        response.set_cookie(
            key="admin_token",
            value=token,
            httponly=True,
            max_age=86400,  # 24 hours
            samesite="lax",
            secure=not settings.debug  # Only send cookie over HTTPS in production
        )
        return response

    # Record failed attempt
    record_login_attempt(client_ip)
    return RedirectResponse(url=f"{ADMIN_PREFIX}/login?error=Senha incorreta", status_code=303)


@router.get("/logout")
async def admin_logout(admin_token: str | None = Cookie(None)):
    """Logout admin and invalidate session."""
    # Invalidate session token before redirect
    if admin_token and admin_token in _admin_sessions:
        del _admin_sessions[admin_token]

    response = RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)
    response.delete_cookie("admin_token")
    return response


# ============== DASHBOARD ==============

@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Admin dashboard."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Get basic statistics
    empresas_count = (await db.execute(select(func.count(Empresa.id)))).scalar() or 0
    rotas_count = (await db.execute(select(func.count(Rota.id)))).scalar() or 0
    horarios_count = (await db.execute(select(func.count(Horario.id)))).scalar() or 0

    # Get access statistics
    estatisticas_service = EstatisticasService(db)
    estatisticas_acessos = await estatisticas_service.get_estatisticas_gerais()
    top_rotas = await estatisticas_service.get_top_rotas(limit=10, days=30)
    acessos_por_dia = await estatisticas_service.get_acessos_por_dia(days=7)
    visitantes_por_dia = await estatisticas_service.get_visitantes_por_dia(days=7)

    # Get last 10 executions
    logs_query = select(LogExecucao).order_by(LogExecucao.timestamp.desc()).limit(10)
    logs = (await db.execute(logs_query)).scalars().all()

    # Get success/error counts from last 7 days
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    success_count = (await db.execute(
        select(func.count(LogExecucao.id)).where(
            LogExecucao.status == "success",
            LogExecucao.timestamp >= seven_days_ago
        )
    )).scalar() or 0
    error_count = (await db.execute(
        select(func.count(LogExecucao.id)).where(
            LogExecucao.status == "error",
            LogExecucao.timestamp >= seven_days_ago
        )
    )).scalar() or 0



    # Get last 5 problems reported
    problemas_query = (
        select(ProblemaRota)
        .options(selectinload(ProblemaRota.rota))
        .order_by(ProblemaRota.data_criacao.desc())
        .limit(5)
    )
    ultimos_problemas = (await db.execute(problemas_query)).scalars().all()
    
    # Get last Sync Logs (Alerts)
    from ..models import SyncLog
    sync_logs_query = (
        select(SyncLog)
        .order_by(SyncLog.created_at.desc())
        .limit(10)
    )
    sync_logs = (await db.execute(sync_logs_query)).scalars().all()

    # Get scheduler info
    scheduler = get_scheduler()
    next_scraping = None
    if scheduler.running:
        job = scheduler.get_job("daily_scraping")
        if job:
            next_scraping = job.next_run_time

    return templates.TemplateResponse(
        "admin/dashboard.html",
        {
            "request": request,
            "stats": {
                "empresas": empresas_count,
                "rotas": rotas_count,
                "horarios": horarios_count,
                "success_7d": success_count,
                "errors_7d": error_count,
            },
            "acessos": estatisticas_acessos,
            "top_rotas": top_rotas,
            "acessos_por_dia": acessos_por_dia,
            "visitantes_por_dia": visitantes_por_dia,
            "next_scraping": next_scraping,
            "logs": logs,
            "ultimos_problemas": ultimos_problemas,
            "sync_logs": sync_logs,
            "page_title": "Dashboard - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        }
    )


@router.get("/problemas", response_class=HTMLResponse)
async def admin_problemas(
    request: Request,
    page: int = Query(1, ge=1),
    status: str = Query("pendentes", pattern="^(todos|pendentes|resolvidos)$"),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Admin problems list."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Base query
    query = select(ProblemaRota).options(selectinload(ProblemaRota.rota))
    
    # Filter by status
    if status == "pendentes":
        query = query.where(ProblemaRota.resolvido == False)
    elif status == "resolvidos":
        query = query.where(ProblemaRota.resolvido == True)
        
    # Ordering
    query = query.order_by(ProblemaRota.data_criacao.desc())
    
    # Pagination
    limit = 20
    offset = (page - 1) * limit
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_items = (await db.execute(count_query)).scalar() or 0
    total_pages = (total_items + limit - 1) // limit
    
    # Get items
    query = query.limit(limit).offset(offset)
    problemas = (await db.execute(query)).scalars().all()

    return templates.TemplateResponse(
        "admin/problemas.html",
        {
            "request": request,
            "problemas": problemas,
            "page": page,
            "total_pages": total_pages,
            "status": status,
            "page_title": "Reportes de Erros - usebusao.com",
            "admin_prefix": ADMIN_PREFIX,
        }
    )
# ============== ACTIONS (with session auth) ==============

@router.post("/api/scraping/trigger")
async def trigger_scraping(
    empresa_id: int | None = None,
    admin_token: str | None = Cookie(None)
):
    """Trigger manual scraping."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = await trigger_manual_scraping(empresa_id)
    return JSONResponse(content=result)


@router.post("/api/empresas/{empresa_id}/toggle")
async def toggle_empresa(
    empresa_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Toggle empresa active status."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    query = select(Empresa).where(Empresa.id == empresa_id)
    empresa = (await db.execute(query)).scalar_one_or_none()

    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa not found")

    empresa.ativa = not empresa.ativa
    await db.commit()
    return {"id": empresa.id, "ativa": empresa.ativa}


@router.post("/api/rotas/{rota_id}/toggle")
async def toggle_rota(
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Toggle rota active status."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    query = select(Rota).where(Rota.id == rota_id)
    rota = (await db.execute(query)).scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota not found")

    rota.ativa = not rota.ativa
    await db.commit()
    return {"id": rota.id, "ativa": rota.ativa}

@router.post("/api/problemas/{problema_id}/resolver")
async def resolver_problema(
    problema_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Mark problem as resolved."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    query = select(ProblemaRota).where(ProblemaRota.id == problema_id)
    problema = (await db.execute(query)).scalar_one_or_none()

    if not problema:
        raise HTTPException(status_code=404, detail="Problema not found")

    problema.resolvido = not problema.resolvido  # Toggle
    await db.commit()
    return {"id": problema.id, "resolvido": problema.resolvido}

@router.get("/api/logs/export")
async def export_logs(
    format: str = Query("json", pattern="^(json|csv)$"),
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Export logs as JSON or CSV."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    since = datetime.utcnow() - timedelta(days=days)
    query = select(LogExecucao).where(LogExecucao.timestamp >= since).order_by(LogExecucao.timestamp.desc())
    logs = (await db.execute(query)).scalars().all()

    if format == "json":
        data = [
            {
                "id": log.id,
                "timestamp": log.timestamp.isoformat(),
                "empresa_id": log.empresa_id,
                "status": log.status,
                "operacao": log.operacao,
                "detalhes": log.detalhes,
                "duracao_segundos": log.duracao_segundos,
            }
            for log in logs
        ]
        return JSONResponse(content=data)

    # CSV
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "timestamp", "empresa_id", "status", "operacao", "detalhes", "duracao_segundos"])
    for log in logs:
        writer.writerow([log.id, log.timestamp.isoformat(), log.empresa_id, log.status, log.operacao, log.detalhes, log.duracao_segundos])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=logs_{days}d.csv"}
    )


# ============== HORARIOS EDITOR ==============

def _group_horarios(horarios: list[Horario]) -> dict:
    """Group horarios by day type: uteis (0-4), sabado (5), domingo (6)."""
    groups: dict[str, list[dict]] = {"uteis": [], "sabado": [], "domingo": []}

    # For uteis, deduplicate by taking dia_semana=0 as representative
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
    """Expand grouped horarios back to individual HorarioScrapedData entries."""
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


@router.get("/horarios", response_class=HTMLResponse)
async def admin_horarios_page(
    request: Request,
    empresa_id: int | None = None,
    rota_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Schedule editor page."""
    if not verify_session(admin_token):
        return RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)

    # Load all active empresas for dropdown
    empresas = (await db.execute(
        select(Empresa).where(Empresa.ativa == True).order_by(Empresa.nome)
    )).scalars().all()

    empresas_json = json.dumps([
        {"id": e.id, "nome": e.nome, "slug": e.slug}
        for e in empresas
    ], ensure_ascii=False)

    # Pre-load horarios if rota_id provided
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


@router.get("/api/rotas-by-empresa/{empresa_id}")
async def api_rotas_by_empresa(
    empresa_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Get routes for a company."""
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
    """Get all horarios for a route, grouped by day type."""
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
    """Save edited horarios for a route."""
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


@router.get("/api/horarios/{rota_id}/export")
async def api_export_horarios(
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Export horarios as XLSX."""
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
    """Import XLSX and return preview/diff (does not apply changes)."""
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

    # Get current horarios for diff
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
    """Confirm and apply imported horarios."""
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
    """Chat with Gemini to edit horarios."""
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
