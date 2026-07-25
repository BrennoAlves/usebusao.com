#!/usr/bin/env python3
"""
Script de seed para adicionar a Viação Presidente ao banco de dados.

Uso: python -m scripts.seeding.seed_presidente
"""

import asyncio
import sys
from pathlib import Path

# Adicionar diretório raiz ao path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sqlalchemy import select

from app.database import AsyncSessionLocal, init_db
from app.models import Empresa


async def seed_presidente() -> int:
    """Adiciona a Viação Presidente ao banco de dados."""

    # Inicializar banco (cria tabelas se necessário)
    await init_db()

    async with AsyncSessionLocal() as db:
        # Verificar se já existe
        query = select(Empresa).where(Empresa.slug == "viacao-presidente")
        result = await db.execute(query)
        existing = result.scalar_one_or_none()

        if existing:
            print(f"Empresa 'Viação Presidente' já existe com ID {existing.id}")
            return existing.id

        # Criar a empresa
        empresa = Empresa(
            nome="Viação Presidente",
            slug="viacao-presidente",
            site_url="https://presidentesjdr.com.br/",
            ativa=True,
        )
        db.add(empresa)
        await db.commit()
        await db.refresh(empresa)

        print(f"Empresa 'Viação Presidente' criada com ID {empresa.id}")
        return empresa.id


if __name__ == "__main__":
    empresa_id = asyncio.run(seed_presidente())
    print(f"\nPronto! Empresa ID: {empresa_id}")
    print("\nPróximos passos:")
    print("1. Instalar browsers Playwright: playwright install chromium")
    print("2. Executar scraping: python -m scripts.ops.run_scraping viacao-presidente")
