import asyncio
import sys
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import selectinload

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.database import AsyncSessionLocal
from app.models import Rota, Empresa

async def dump_schedules():
    async with AsyncSessionLocal() as db:
        # Get DKN company
        query = select(Empresa).where(Empresa.slug == "dkn-transporte")
        result = await db.execute(query)
        empresa = result.scalar_one_or_none()
        
        if not empresa:
            print("Empresa DKN não encontrada.")
            return

        # Get routes with schedules
        query = (
            select(Rota)
            .where(Rota.empresa_id == empresa.id)
            .options(selectinload(Rota.horarios))
            .order_by(Rota.numero)
        )
        result = await db.execute(query)
        rotas = result.scalars().all()

        print(f"=== Horários DKN Transporte ({len(rotas)} rotas) ===")
        for rota in rotas:
            print(f"\nROTA {rota.numero} - {rota.nome}")
            # print(f"Link PDF (suposto): {rota.url}") # Removed: Rota model has no url attribute 
            # In my scraper I stored raw href in 'url' key of the dict, but Rota model doesn't store the PDF url specifically in a standardized way usually? 
            # Wait, `Rota` model has `url`? No. 
            # Checking Rota model... It doesn't have a 'url' column in the definition I saw earlier (lines 13-25 of rota.py).
            # The scraper uses it to fetch, but where is it stored? 
            # Ah, the scraper converts it to internal representation. The DB storage of the source URL... 
            # Let's check `Rota` model again.
            
            # Re-checking Rota model in my memory / user state...
            # I saw `app/models/rota.py` earlier.
            # It has: numero, nome, origem, destino, tipo, descricao, ativa.
            # It does NOT have a URL column for the PDF!
            
            # This means I cannot easily link back to the PDF from the DB record alone unless I re-scrape or if I stored it in `descricao`?
            # In validation step, I need the PDF URL. 
            # The scraper found it. But if it's not saved in DB, I have to re-scrape to find the URL for verification.
            
            # Sorting schedules
            horarios = sorted(rota.horarios, key=lambda h: (h.dia_semana, h.hora))
            
            # Group by day
            dias = {0: "Seg-Sex", 5: "Sábado", 6: "Domingo"}
            for dia_num, dia_nome in dias.items():
                schedules = [h for h in horarios if h.dia_semana == dia_num]
                if schedules:
                    print(f"  {dia_nome}:")
                    # Group by observation (direction)
                    obs_groups = {}
                    for h in schedules:
                        obs = h.observacao or "Geral"
                        if obs not in obs_groups: obs_groups[obs] = []
                        obs_groups[obs].append(str(h.hora)[:5])
                    
                    for obs, times in obs_groups.items():
                        print(f"    {obs}: {', '.join(times)}")

if __name__ == "__main__":
    asyncio.run(dump_schedules())
