"""
Ações administrativas do painel admin.

Endpoints para operações como toggle de empresa/rota,
disparo de scraping, resolução de problemas e exportação de logs.
"""
import csv
import io
from datetime import datetime, timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Empresa, Rota, LogExecucao, ProblemaRota
from ...services.scheduler import trigger_manual_scraping
from .dependencias import verify_session

router = APIRouter()


@router.post("/api/scraping/trigger")
async def trigger_scraping(
    empresa_id: int | None = None,
    admin_token: str | None = Cookie(None)
):
    """Dispara scraping manual para uma ou todas as empresas."""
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
    """Alterna o status ativo/inativo de uma empresa."""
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
    """Alterna o status ativo/inativo de uma rota."""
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
    """Alterna o status resolvido/pendente de um problema reportado."""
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
    """Exporta logs de execução como JSON ou CSV."""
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
