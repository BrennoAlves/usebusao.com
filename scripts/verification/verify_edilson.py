import asyncio
import sys
import os

# Add app to path
sys.path.append(os.getcwd())

from app.scrapers.edilson import EdilsonScraper

async def test_edilson():
    print("Testing Edilson Scraper (Consolidated Logic)...")
    scraper = EdilsonScraper(1, "viacao-edilson", "https://viacaoedilson.com.br/horarios.html")
    
    try:
        async with scraper:
            print("Fetching routes...")
            result = await scraper.scrape_all()
            
            print(f"Found {len(result['rotas'])} routes.")
            for rota in result['rotas']:
                print(f"Route: {rota['numero']} - {rota['nome']}")
                
            print(f"Found schedules for {len(result['horarios'])} routes.")
            for route_id, schedules in result['horarios'].items():
                print(f"Route {route_id}: {len(schedules)} departures")
                
                # Check observations distribution
                obs_counts = {}
                for h in schedules:
                    obs = h.get('observacao') or "Normais (Sem obs)"
                    obs_counts[obs] = obs_counts.get(obs, 0) + 1
                
                print(f"  Observations Breakdown:")
                for obs, count in sorted(obs_counts.items()):
                    print(f"    - {obs}: {count}")

                if schedules:
                    print(f"  First: {schedules[0]}")
            
            if result['errors']:
                print("Errors found:")
                for err in result['errors']:
                    print(f"  - {err}")
                    
    except Exception as e:
        print(f"Test failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test_edilson())
