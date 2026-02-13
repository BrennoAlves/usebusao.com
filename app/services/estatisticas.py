"""
Serviço de estatísticas de acesso.

Registra acessos às rotas, calcula estatísticas gerais,
rotas mais populares, acessos por dia e visitantes únicos.
"""
import hashlib
import re
from datetime import datetime, timedelta

from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models import Acesso, Rota, Empresa
from ..utils.cache import cache_1h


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

    @staticmethod
    def normalizar_origem(origem: str | None) -> str | None:
        """
        Normaliza origem de tráfego para formato seguro.

        Regras:
        - Aceita apenas slug simples: letras minúsculas, números, "_" e "-".
        - Bloqueia URLs/paths e padrões suspeitos (ex.: metadata cloud).
        - Retorna None quando a origem for inválida.
        """
        if not origem:
            return None

        valor = origem.strip().lower()
        if not valor:
            return None

        # Evita payloads de URL/path e padrões comuns de SSRF probing.
        suspeitos = (
            "://",
            "/",
            "\\",
            "?",
            "&",
            "=",
            "%",
            "@",
            ":",
            "169.254.169.254",
            "latest/meta-data",
            "metadata.google.internal",
            "metadata/instance",
            "localhost",
            "127.",
            "::1",
        )
        if any(token in valor for token in suspeitos):
            return None

        # Mantém apenas caracteres de slug.
        valor = re.sub(r"[^a-z0-9_-]+", "_", valor)
        valor = valor.strip("_-")

        if not valor:
            return None
        if len(valor) > 50:
            valor = valor[:50]

        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,49}", valor):
            return None

        return valor



    async def registrar_acesso(
        self,
        rota_id: int | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
        origem: str | None = None
    ) -> Acesso | None:
        """Register a route or page access."""
        # Bot filtering
        if user_agent:
            ua_lower = user_agent.lower()
            bots = [
                'bot', 'spider', 'crawl', 'slurp', 'mediapartners',
                'facebookexternalhit', 'whatsapp', 'telegram'
            ]
            if any(bot in ua_lower for bot in bots):
                return None

        origem_sanitizada = self.normalizar_origem(origem)

        acesso = Acesso(
            rota_id=rota_id,
            ip_hash=self.hash_ip(ip) if ip else None,
            user_agent=user_agent[:255] if user_agent else None,
            origem=origem_sanitizada
        )
        self.db.add(acesso)
        await self.db.flush()
        return acesso

    async def get_acessos_por_origem(self, days: int = 30) -> list[dict]:
        """Get access count grouped by origin (source)."""
        since = datetime.utcnow() - timedelta(days=days)
        
        query = (
            select(
                Acesso.origem,
                func.count(Acesso.id).label("total")
            )
            .where(
                Acesso.timestamp >= since,
                Acesso.origem != None
            )
            .group_by(Acesso.origem)
            .order_by(desc("total"))
        )
        
        result = await self.db.execute(query)

        # Filtra lixo histórico e consolida por origem normalizada.
        acumulado: dict[str, int] = {}
        for row in result.all():
            origem = self.normalizar_origem(row.origem)
            if not origem:
                continue
            acumulado[origem] = acumulado.get(origem, 0) + int(row.total or 0)

        return [
            {"origem": origem, "total": total}
            for origem, total in sorted(acumulado.items(), key=lambda item: item[1], reverse=True)
        ]

    @cache_1h
    async def get_rotas_populares(self, limit: int = 6, days: int = 30) -> list[dict]:
        """Get most popular routes based on access count."""
        print(f"DEBUG: get_rotas_populares called limit={limit} days={days}")
        since = datetime.utcnow() - timedelta(days=days)

        total_acessos_col = func.count(Acesso.id).label("total_acessos")

        # Select specific columns to satisfy Postgres GROUP BY requirement
        query = (
            select(
                Rota.id,
                Rota.numero,
                Rota.nome,
                Empresa.nome.label("empresa_nome"),
                Empresa.slug.label("empresa_slug"),
                total_acessos_col
            )
            .join(Empresa, Rota.empresa_id == Empresa.id)
            .outerjoin(Acesso, Acesso.rota_id == Rota.id)
            .where(
                Rota.ativa == True,
                (Acesso.timestamp >= since) | (Acesso.id == None)
            )
            .group_by(
                Rota.id,
                Rota.numero,
                Rota.nome,
                Empresa.nome,
                Empresa.slug
            )
            .order_by(desc(total_acessos_col))
            .limit(limit)
        )

        try:
            print("DEBUG: Executing query get_rotas_populares")
            result = await self.db.execute(query)
            rows = result.all()
            print(f"DEBUG: Query success, rows={len(rows)}")

            return [
                {
                    "id": row.id,
                    "numero": row.numero,
                    "nome": row.nome,
                    "empresa_nome": row.empresa_nome,
                    "empresa_slug": row.empresa_slug,
                    "acessos": row.total_acessos or 0,
                }
                for row in rows
            ]
        except Exception as e:
            print(f"DEBUG: Error in get_rotas_populares: {e}")
            raise e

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

    async def get_visitantes_por_dia(self, days: int = 7) -> list[dict]:
        """Retorna visitantes únicos por dia (por ip_hash distinto)."""
        since = datetime.utcnow() - timedelta(days=days)

        query = (
            select(
                func.date(Acesso.timestamp).label("data"),
                func.count(func.distinct(Acesso.ip_hash)).label("visitantes")
            )
            .where(Acesso.timestamp >= since, Acesso.ip_hash != None)
            .group_by(func.date(Acesso.timestamp))
            .order_by(func.date(Acesso.timestamp))
        )

        result = await self.db.execute(query)
        rows = result.all()

        return [{"data": str(data), "visitantes": visitantes} for data, visitantes in rows]

    async def get_top_rotas(self, limit: int = 10, days: int = 30) -> list[dict]:
        """Get top routes with access count for admin."""
        print(f"DEBUG: get_top_rotas called limit={limit} days={days}")
        since = datetime.utcnow() - timedelta(days=days)

        total_acessos_col = func.count(Acesso.id).label("total_acessos")

        query = (
            select(
                Rota.id,
                Rota.numero,
                Rota.nome,
                Empresa.nome.label("empresa_nome"),
                total_acessos_col
            )
            .join(Empresa, Rota.empresa_id == Empresa.id)
            .join(Acesso, Acesso.rota_id == Rota.id)
            .where(Acesso.timestamp >= since)
            .group_by(
                Rota.id,
                Rota.numero,
                Rota.nome,
                Empresa.nome
            )
            .order_by(desc(total_acessos_col))
            .limit(limit)
        )

        try:
            print("DEBUG: Executing query get_top_rotas")
            result = await self.db.execute(query)
            rows = result.all()
            print(f"DEBUG: Query success, rows={len(rows)}")

            return [
                {
                    "id": row.id,
                    "numero": row.numero,
                    "nome": row.nome,
                    "empresa_nome": row.empresa_nome,
                    "acessos": row.total_acessos,
                }
                for row in rows
            ]
        except Exception as e:
            print(f"DEBUG: Error in get_top_rotas: {e}")
            raise e
