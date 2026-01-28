import asyncio
from sqlalchemy import select
from app.database import AsyncSessionLocal
from app.models import Rota, Empresa

from sqlalchemy.orm import joinedload

async def main():
    async with AsyncSessionLocal() as db:
        query = select(Rota).where(Rota.observacoes != None).options(joinedload(Rota.empresa))
        result = await db.execute(query)
        rotas = result.scalars().all()
        
        print(f"Found {len(rotas)} routes with observations.")
        
        by_company = {}
        for rota in rotas:
            company = rota.empresa
            if company.nome not in by_company:
                by_company[company.nome] = []
            by_company[company.nome].append(rota)
            
        for company_name, routes in by_company.items():
            print(f"\n--- {company_name} ({len(routes)}) ---")
            for r in routes:
                print(f"Rota {r.numero}: {r.observacoes[:100]}...")

if __name__ == "__main__":
    asyncio.run(main())
