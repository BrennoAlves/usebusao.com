"""
Helpers para geração de slugs únicos de rotas.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Rota
from ..models.rota import gerar_slug_rota

MAX_ROUTE_SLUG_LEN = 200


def _normalize_company_slug(company_slug: str | None) -> str:
    """Normaliza slug da empresa para compor sufixo seguro."""
    if not company_slug:
        return "empresa"

    normalized = re.sub(r"[^a-z0-9-]+", "-", company_slug.lower()).strip("-")
    return normalized or "empresa"


def _truncate_with_suffix(base: str, suffix: str = "") -> str:
    """
    Trunca base preservando sufixo final dentro do limite do campo de slug.
    """
    allowed_base_len = MAX_ROUTE_SLUG_LEN - len(suffix)
    if allowed_base_len < 1:
        # Cenário extremo improvável com sufixo gigantesco.
        return suffix[-MAX_ROUTE_SLUG_LEN:]

    trimmed_base = base[:allowed_base_len].strip("-")
    if not trimmed_base:
        trimmed_base = "rota"[:allowed_base_len]

    return f"{trimmed_base}{suffix}"


async def _slug_exists(
    db: AsyncSession,
    candidate: str,
    exclude_rota_id: int | None = None,
) -> bool:
    query = select(Rota.id).where(Rota.slug == candidate)
    if exclude_rota_id is not None:
        query = query.where(Rota.id != exclude_rota_id)

    result = await db.execute(query)
    return result.scalar_one_or_none() is not None


async def resolve_unique_route_slug(
    db: AsyncSession,
    numero: str,
    nome: str,
    empresa_slug: str | None,
    exclude_rota_id: int | None = None,
) -> str:
    """
    Resolve slug único para rota na ordem:
    1) base
    2) base-empresa_slug
    3) base-empresa_slug-2, -3, ...
    """
    base = gerar_slug_rota(str(numero), nome).strip("-") or "rota"
    company = _normalize_company_slug(empresa_slug)
    company_base = f"{base}-{company}"

    first = _truncate_with_suffix(base)
    if not await _slug_exists(db, first, exclude_rota_id):
        return first

    second = _truncate_with_suffix(company_base)
    if not await _slug_exists(db, second, exclude_rota_id):
        return second

    counter = 2
    while True:
        suffix = f"-{counter}"
        candidate = _truncate_with_suffix(company_base, suffix=suffix)
        if not await _slug_exists(db, candidate, exclude_rota_id):
            return candidate
        counter += 1
