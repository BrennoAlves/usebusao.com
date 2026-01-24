from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Header, Request, Query
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database import get_db
from ..models import Empresa, Rota, Horario, LogExecucao, MudancaHorario
from ..schemas.log_execucao import LogResponse, LogStats
from ..services.scheduler import trigger_manual_scraping

router = APIRouter()
settings = get_settings()

# Setup templates
frontend_path = Path(__file__).parent.parent.parent.parent / "frontend"
templates = Jinja2Templates(directory=frontend_path / "templates")


def verify_api_key(x_api_key: str = Header(None)):
    """Verify the admin API key."""
    if x_api_key != settings.admin_api_key:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return True


@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(verify_api_key)
):
    """Admin dashboard page."""
    # Get statistics
    empresas_count = await db.execute(select(func.count(Empresa.id)))
    rotas_count = await db.execute(select(func.count(Rota.id)))
    horarios_count = await db.execute(select(func.count(Horario.id)))

    # Get last 10 executions
    logs_query = (
        select(LogExecucao)
        .order_by(LogExecucao.timestamp.desc())
        .limit(10)
    )
    logs_result = await db.execute(logs_query)
    logs = logs_result.scalars().all()

    # Get success/error counts from last 7 days
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    success_query = select(func.count(LogExecucao.id)).where(
        LogExecucao.status == "success",
        LogExecucao.timestamp >= seven_days_ago
    )
    error_query = select(func.count(LogExecucao.id)).where(
        LogExecucao.status == "error",
        LogExecucao.timestamp >= seven_days_ago
    )

    success_count = (await db.execute(success_query)).scalar() or 0
    error_count = (await db.execute(error_query)).scalar() or 0

    return templates.TemplateResponse(
        "admin/dashboard.html",
        {
            "request": request,
            "stats": {
                "empresas": empresas_count.scalar() or 0,
                "rotas": rotas_count.scalar() or 0,
                "horarios": horarios_count.scalar() or 0,
                "success_7d": success_count,
                "errors_7d": error_count,
            },
            "logs": logs,
            "page_title": "Admin Dashboard - HorarioBus",
        }
    )


@router.get("/logs", response_class=HTMLResponse)
async def admin_logs(
    request: Request,
    empresa_id: int | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(verify_api_key)
):
    """Admin logs page."""
    per_page = 50
    offset = (page - 1) * per_page

    # Build query
    query = select(LogExecucao).order_by(LogExecucao.timestamp.desc())

    if empresa_id:
        query = query.where(LogExecucao.empresa_id == empresa_id)
    if status:
        query = query.where(LogExecucao.status == status)

    query = query.offset(offset).limit(per_page)

    result = await db.execute(query)
    logs = result.scalars().all()

    # Get total count
    count_query = select(func.count(LogExecucao.id))
    if empresa_id:
        count_query = count_query.where(LogExecucao.empresa_id == empresa_id)
    if status:
        count_query = count_query.where(LogExecucao.status == status)

    total = (await db.execute(count_query)).scalar() or 0
    total_pages = (total + per_page - 1) // per_page

    # Get empresas for filter
    empresas_result = await db.execute(select(Empresa).order_by(Empresa.nome))
    empresas = empresas_result.scalars().all()

    return templates.TemplateResponse(
        "admin/logs.html",
        {
            "request": request,
            "logs": logs,
            "empresas": empresas,
            "current_empresa_id": empresa_id,
            "current_status": status,
            "page": page,
            "total_pages": total_pages,
            "page_title": "Logs - Admin - HorarioBus",
        }
    )


@router.get("/controles", response_class=HTMLResponse)
async def admin_controles(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(verify_api_key)
):
    """Admin controls page."""
    # Get all empresas with their status
    empresas_result = await db.execute(
        select(Empresa).order_by(Empresa.nome)
    )
    empresas = empresas_result.scalars().all()

    return templates.TemplateResponse(
        "admin/controles.html",
        {
            "request": request,
            "empresas": empresas,
            "page_title": "Controles - Admin - HorarioBus",
        }
    )


@router.post("/api/scraping/trigger")
async def trigger_scraping(
    empresa_id: int | None = None,
    _: bool = Depends(verify_api_key)
):
    """Trigger manual scraping."""
    result = await trigger_manual_scraping(empresa_id)
    return JSONResponse(content=result)


@router.post("/api/empresas/{empresa_id}/toggle")
async def toggle_empresa(
    empresa_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(verify_api_key)
):
    """Toggle empresa active status."""
    query = select(Empresa).where(Empresa.id == empresa_id)
    result = await db.execute(query)
    empresa = result.scalar_one_or_none()

    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa not found")

    empresa.ativa = not empresa.ativa
    await db.commit()

    return {"id": empresa.id, "ativa": empresa.ativa}


@router.post("/api/rotas/{rota_id}/toggle")
async def toggle_rota(
    rota_id: int,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(verify_api_key)
):
    """Toggle rota active status."""
    query = select(Rota).where(Rota.id == rota_id)
    result = await db.execute(query)
    rota = result.scalar_one_or_none()

    if not rota:
        raise HTTPException(status_code=404, detail="Rota not found")

    rota.ativa = not rota.ativa
    await db.commit()

    return {"id": rota.id, "ativa": rota.ativa}


@router.get("/api/logs/export")
async def export_logs(
    format: str = Query("json", pattern="^(json|csv)$"),
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(verify_api_key)
):
    """Export logs as JSON or CSV."""
    since = datetime.utcnow() - timedelta(days=days)

    query = (
        select(LogExecucao)
        .where(LogExecucao.timestamp >= since)
        .order_by(LogExecucao.timestamp.desc())
    )
    result = await db.execute(query)
    logs = result.scalars().all()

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
                "rotas_atualizadas": log.rotas_atualizadas,
                "horarios_atualizados": log.horarios_atualizados,
            }
            for log in logs
        ]
        return JSONResponse(content=data)

    else:  # CSV
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "id", "timestamp", "empresa_id", "status", "operacao",
            "detalhes", "duracao_segundos", "rotas_atualizadas", "horarios_atualizados"
        ])

        for log in logs:
            writer.writerow([
                log.id,
                log.timestamp.isoformat(),
                log.empresa_id,
                log.status,
                log.operacao,
                log.detalhes,
                log.duracao_segundos,
                log.rotas_atualizadas,
                log.horarios_atualizados,
            ])

        from fastapi.responses import Response
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=logs_{days}d.csv"}
        )
