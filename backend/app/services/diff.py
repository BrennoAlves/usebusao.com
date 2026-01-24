from datetime import datetime, time
from typing import Any

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Horario, MudancaHorario, Rota
from ..config import get_context_logger


class DiffService:
    """Service for detecting and recording schedule changes."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def compare_and_update_horarios(
        self,
        rota_id: int,
        new_horarios: list[dict[str, Any]]
    ) -> dict[str, int]:
        """
        Compare new schedules with existing ones and record changes.

        Args:
            rota_id: ID of the route
            new_horarios: List of new schedule dictionaries

        Returns:
            Dictionary with counts: adicoes, remocoes, alteracoes
        """
        logger = get_context_logger(rota_id=rota_id, operation="diff")

        # Get existing schedules
        query = select(Horario).where(Horario.rota_id == rota_id)
        result = await self.db.execute(query)
        existing = result.scalars().all()

        # Create lookup maps
        existing_map = {}
        for h in existing:
            hora_str = h.hora.strftime("%H:%M") if isinstance(h.hora, time) else str(h.hora)
            key = (h.dia_semana, hora_str)
            existing_map[key] = h

        new_map = {}
        for h in new_horarios:
            key = (h["dia_semana"], h["hora"])
            new_map[key] = h

        stats = {"adicoes": 0, "remocoes": 0, "alteracoes": 0}

        # Find additions
        for key, new_h in new_map.items():
            if key not in existing_map:
                stats["adicoes"] += 1
                await self._record_change(
                    rota_id=rota_id,
                    tipo=MudancaHorario.TIPO_ADICAO,
                    dia_semana=key[0],
                    hora_nova=key[1],
                    detalhes=f"Novo horário adicionado: {key[1]} ({self._dia_nome(key[0])})"
                )
                logger.info(f"Addition detected: {key}")

        # Find removals
        for key, existing_h in existing_map.items():
            if key not in new_map:
                stats["remocoes"] += 1
                await self._record_change(
                    rota_id=rota_id,
                    tipo=MudancaHorario.TIPO_REMOCAO,
                    dia_semana=key[0],
                    hora_anterior=key[1],
                    detalhes=f"Horário removido: {key[1]} ({self._dia_nome(key[0])})"
                )
                logger.info(f"Removal detected: {key}")

        # Check for modifications (same day, different observation)
        for key in set(existing_map.keys()) & set(new_map.keys()):
            existing_h = existing_map[key]
            new_h = new_map[key]

            if existing_h.observacao != new_h.get("observacao"):
                stats["alteracoes"] += 1
                await self._record_change(
                    rota_id=rota_id,
                    tipo=MudancaHorario.TIPO_ALTERACAO,
                    dia_semana=key[0],
                    hora_anterior=key[1],
                    hora_nova=key[1],
                    detalhes=f"Observação alterada de '{existing_h.observacao}' para '{new_h.get('observacao')}'"
                )
                logger.info(f"Modification detected: {key}")

        # Update the database with new schedules
        if stats["adicoes"] > 0 or stats["remocoes"] > 0 or stats["alteracoes"] > 0:
            await self._update_horarios(rota_id, new_horarios)
            logger.info(f"Updated schedules: {stats}")

        return stats

    async def _record_change(
        self,
        rota_id: int,
        tipo: str,
        dia_semana: int | None = None,
        hora_anterior: str | None = None,
        hora_nova: str | None = None,
        detalhes: str | None = None
    ):
        """Record a schedule change in the database."""
        mudanca = MudancaHorario(
            rota_id=rota_id,
            data=datetime.utcnow(),
            tipo=tipo,
            dia_semana=dia_semana,
            hora_anterior=hora_anterior,
            hora_nova=hora_nova,
            detalhes=detalhes,
        )
        self.db.add(mudanca)

    async def _update_horarios(self, rota_id: int, new_horarios: list[dict]):
        """Replace all schedules for a route with new ones."""
        # Delete existing
        await self.db.execute(
            delete(Horario).where(Horario.rota_id == rota_id)
        )

        # Add new schedules
        for h in new_horarios:
            horario = Horario(
                rota_id=rota_id,
                dia_semana=h["dia_semana"],
                hora=datetime.strptime(h["hora"], "%H:%M").time(),
                observacao=h.get("observacao"),
            )
            self.db.add(horario)

    def _dia_nome(self, dia: int) -> str:
        """Get day name from number."""
        dias = {
            0: "Segunda-feira",
            1: "Terça-feira",
            2: "Quarta-feira",
            3: "Quinta-feira",
            4: "Sexta-feira",
            5: "Sábado",
            6: "Domingo",
        }
        return dias.get(dia, "Desconhecido")

    async def cleanup_old_changes(self, days: int = 30):
        """Remove changes older than specified days."""
        from datetime import timedelta

        cutoff = datetime.utcnow() - timedelta(days=days)
        await self.db.execute(
            delete(MudancaHorario).where(MudancaHorario.data < cutoff)
        )

    async def get_recent_changes(
        self,
        empresa_id: int | None = None,
        days: int = 7,
        limit: int = 50
    ) -> list[MudancaHorario]:
        """Get recent changes, optionally filtered by company."""
        from datetime import timedelta
        from sqlalchemy.orm import selectinload

        cutoff = datetime.utcnow() - timedelta(days=days)
        query = (
            select(MudancaHorario)
            .options(selectinload(MudancaHorario.rota).selectinload(Rota.empresa))
            .where(MudancaHorario.data >= cutoff)
            .order_by(MudancaHorario.data.desc())
            .limit(limit)
        )

        if empresa_id:
            query = query.join(Rota).where(Rota.empresa_id == empresa_id)

        result = await self.db.execute(query)
        return result.scalars().all()
