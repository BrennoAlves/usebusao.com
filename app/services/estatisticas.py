import hashlib
from datetime import datetime, timedelta

from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models import Acesso, Rota, Empresa


class EstatisticasService:
    """Service for managing access statistics."""

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def hash_ip(ip: str) -> str:
        """Hash IP address for privacy with salt."""
        settings = get_settings()
        salted_ip = f"{settings.ip_hash_salt}{ip}"
        return hashlib.sha256(salted_ip.encode()).hexdigest()[:16]

    async def registrar_acesso(
        self,
        rota_id: int,
        ip: str | None = None,
        user_agent: str | None = None
    ) -> Acesso:
        """Register a route access."""
        acesso = Acesso(
            rota_id=rota_id,
            ip_hash=self.hash_ip(ip) if ip else None,
            user_agent=user_agent[:255] if user_agent else None,
        )
        self.db.add(acesso)
        await self.db.flush()
        return acesso

    async def get_rotas_populares(self, limit: int = 6, days: int = 30) -> list[dict]:
        """Get most popular routes based on access count."""
        since = datetime.utcnow() - timedelta(days=days)

        total_acessos_col = func.count(Acesso.id).label("total_acessos")

        query = (
            select(
                Rota,
                Empresa,
                total_acessos_col
            )
            .join(Empresa, Rota.empresa_id == Empresa.id)
            .outerjoin(Acesso, Acesso.rota_id == Rota.id)
            .where(
                Rota.ativa == True,
                (Acesso.timestamp >= since) | (Acesso.id == None)
            )
            .group_by(Rota.id, Empresa.id)
            .order_by(desc(total_acessos_col))
            .limit(limit)
        )

        result = await self.db.execute(query)
        rows = result.all()

        return [
            {
                "id": rota.id,
                "numero": rota.numero,
                "nome": rota.nome,
                "empresa_nome": empresa.nome,
                "empresa_slug": empresa.slug,
                "acessos": total_acessos or 0,
            }
            for rota, empresa, total_acessos in rows
        ]

    async def get_estatisticas_gerais(self) -> dict:
        """Get general statistics for admin dashboard."""
        now = datetime.utcnow()
        hoje = now.replace(hour=0, minute=0, second=0, microsecond=0)
        semana = now - timedelta(days=7)
        mes = now - timedelta(days=30)

        # Total de acessos
        total_acessos = (await self.db.execute(
            select(func.count(Acesso.id))
        )).scalar() or 0

        # Acessos hoje
        acessos_hoje = (await self.db.execute(
            select(func.count(Acesso.id)).where(Acesso.timestamp >= hoje)
        )).scalar() or 0

        # Acessos na semana
        acessos_semana = (await self.db.execute(
            select(func.count(Acesso.id)).where(Acesso.timestamp >= semana)
        )).scalar() or 0

        # Acessos no mês
        acessos_mes = (await self.db.execute(
            select(func.count(Acesso.id)).where(Acesso.timestamp >= mes)
        )).scalar() or 0

        # Rotas únicas acessadas hoje
        rotas_unicas_hoje = (await self.db.execute(
            select(func.count(func.distinct(Acesso.rota_id))).where(Acesso.timestamp >= hoje)
        )).scalar() or 0

        # Visitantes únicos hoje (por IP hash)
        visitantes_unicos_hoje = (await self.db.execute(
            select(func.count(func.distinct(Acesso.ip_hash))).where(
                Acesso.timestamp >= hoje,
                Acesso.ip_hash != None
            )
        )).scalar() or 0

        return {
            "total_acessos": total_acessos,
            "acessos_hoje": acessos_hoje,
            "acessos_semana": acessos_semana,
            "acessos_mes": acessos_mes,
            "rotas_unicas_hoje": rotas_unicas_hoje,
            "visitantes_unicos_hoje": visitantes_unicos_hoje,
        }

    async def get_acessos_por_dia(self, days: int = 7) -> list[dict]:
        """Get access count per day for chart."""
        since = datetime.utcnow() - timedelta(days=days)

        # SQLite date function
        query = (
            select(
                func.date(Acesso.timestamp).label("data"),
                func.count(Acesso.id).label("acessos")
            )
            .where(Acesso.timestamp >= since)
            .group_by(func.date(Acesso.timestamp))
            .order_by(func.date(Acesso.timestamp))
        )

        result = await self.db.execute(query)
        rows = result.all()

        return [{"data": str(data), "acessos": acessos} for data, acessos in rows]

    async def get_top_rotas(self, limit: int = 10, days: int = 30) -> list[dict]:
        """Get top routes with access count for admin."""
        since = datetime.utcnow() - timedelta(days=days)

        total_acessos_col = func.count(Acesso.id).label("total_acessos")

        query = (
            select(
                Rota,
                Empresa,
                total_acessos_col
            )
            .join(Empresa, Rota.empresa_id == Empresa.id)
            .join(Acesso, Acesso.rota_id == Rota.id)
            .where(Acesso.timestamp >= since)
            .group_by(Rota.id, Empresa.id)
            .order_by(desc(total_acessos_col))
            .limit(limit)
        )

        result = await self.db.execute(query)
        rows = result.all()

        return [
            {
                "id": rota.id,
                "numero": rota.numero,
                "nome": rota.nome,
                "empresa_nome": empresa.nome,
                "acessos": total_acessos,
            }
            for rota, empresa, total_acessos in rows
        ]
