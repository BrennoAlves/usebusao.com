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
from openpyxl import Workbook
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Empresa, Rota, LogExecucao, ProblemaRota, Recado
from ...services.scheduler import trigger_manual_scraping
from .dependencias import verify_session

router = APIRouter()


def _parse_optional_int(value: str | None) -> int | None:
    """Converte query string opcional para inteiro, aceitando vazio."""
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned == "":
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Parâmetro inteiro inválido") from exc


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


@router.get("/api/empresas/list")
async def listar_empresas_para_acoes_rapidas(
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Retorna lista simples de empresas para ações rápidas do sidebar."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    empresas = (
        await db.execute(select(Empresa).order_by(Empresa.nome))
    ).scalars().all()
    return JSONResponse(
        content=[
            {
                "id": empresa.id,
                "nome": empresa.nome,
                "ativa": bool(empresa.ativa),
            }
            for empresa in empresas
        ]
    )


@router.get("/api/sidebar-indicators")
async def sidebar_indicators(
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None),
):
    """Retorna indicadores de novos itens para badges do menu lateral."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    avisos_pendentes = (
        await db.execute(
            select(func.count(ProblemaRota.id)).where(ProblemaRota.resolvido.is_(False))
        )
    ).scalar() or 0

    recados_nao_lidos = (
        await db.execute(
            select(func.count(Recado.id)).where(
                Recado.lido.is_(False),
                Recado.arquivado.is_(False),
            )
        )
    ).scalar() or 0

    return JSONResponse(
        content={
            "avisos_pendentes": int(avisos_pendentes),
            "recados_nao_lidos": int(recados_nao_lidos),
        }
    )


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
    format: str = Query("json", pattern="^(json|csv|xlsx)$"),
    days: int = Query(30, ge=1, le=90),
    empresa_id: str | None = Query(None),
    status: str | None = Query(None, pattern="^(success|error|warning)$"),
    operacao: str | None = Query(None),
    only_with_changes: int = Query(0, ge=0, le=1),
    db: AsyncSession = Depends(get_db),
    admin_token: str | None = Cookie(None)
):
    """Exporta logs de execução como JSON, CSV ou XLSX."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    empresa_id_value = _parse_optional_int(empresa_id)
    status_value = (status or "").strip()
    operacao_value = (operacao or "").strip()
    only_with_changes_value = only_with_changes == 1
    since = datetime.utcnow() - timedelta(days=days)
    query = select(LogExecucao).where(LogExecucao.timestamp >= since)
    if empresa_id_value:
        query = query.where(LogExecucao.empresa_id == empresa_id_value)
    if status_value:
        query = query.where(LogExecucao.status == status_value)
    if operacao_value:
        query = query.where(LogExecucao.operacao == operacao_value)
    if only_with_changes_value:
        query = query.where(
            (func.coalesce(LogExecucao.rotas_atualizadas, 0) > 0) |
            (func.coalesce(LogExecucao.horarios_atualizados, 0) > 0)
        )

    query = query.order_by(LogExecucao.timestamp.desc())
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
                "rotas_atualizadas": log.rotas_atualizadas,
                "horarios_atualizados": log.horarios_atualizados,
            }
            for log in logs
        ]
        return JSONResponse(content=data)

    if format == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Logs"
        headers = [
            "id",
            "timestamp",
            "empresa_id",
            "status",
            "operacao",
            "detalhes",
            "duracao_segundos",
            "rotas_atualizadas",
            "horarios_atualizados",
        ]
        ws.append(headers)
        for log in logs:
            ws.append([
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

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return Response(
            content=output.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=logs_{days}d.xlsx"}
        )

    # CSV
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "id",
        "timestamp",
        "empresa_id",
        "status",
        "operacao",
        "detalhes",
        "duracao_segundos",
        "rotas_atualizadas",
        "horarios_atualizados",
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

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=logs_{days}d.csv"}
    )
