"""Script de seed para cadastrar a empresa DKN Transporte no banco."""
import asyncio
import sys
from pathlib import Path
from datetime import datetime

# Adiciona diretório raiz ao path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.database import AsyncSessionLocal
from app.models import Empresa
from sqlalchemy import select

async def seed_dkn():
    """Cria ou atualiza a empresa DKN Transporte e suas rotas no banco."""
    async with AsyncSessionLocal() as db:
        print("Checking if DKN Transporte exists...")
        query = select(Empresa).where(Empresa.slug == "dkn-transporte")
        result = await db.execute(query)
        existing = result.scalar_one_or_none()
        
        if existing:
            print("DKN Transporte already exists.")
            return

        print("Creating DKN Transporte...")
        empresa = Empresa(
            nome="DKN Transporte",
            slug="dkn-transporte",
            site_url="https://dkntransporte.com.br/horarios",
            ativa=True,
            created_at=datetime.utcnow()
        )
        db.add(empresa)
        await db.commit()
        print(f"Created DKN Transporte with ID: {empresa.id}")

if __name__ == "__main__":
    asyncio.run(seed_dkn())
