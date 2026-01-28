import asyncio
import sys
from pathlib import Path
from datetime import datetime

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.database import AsyncSessionLocal
from app.models import Empresa
from sqlalchemy import select

async def seed_edilson():
    async with AsyncSessionLocal() as db:
        print("Checking if Viacao Edilson exists...")
        query = select(Empresa).where(Empresa.slug == "viacao-edilson")
        result = await db.execute(query)
        existing = result.scalar_one_or_none()
        
        if existing:
            print("Viacao Edilson already exists.")
            return

        print("Creating Viacao Edilson...")
        empresa = Empresa(
            nome="Viacao Edilson",
            slug="viacao-edilson",
            site_url="https://viacaoedilson.com.br/horarios.html",
            ativa=True,
            created_at=datetime.utcnow()
        )
        db.add(empresa)
        await db.commit()
        print(f"Created Viacao Edilson with ID: {empresa.id}")

if __name__ == "__main__":
    asyncio.run(seed_edilson())
