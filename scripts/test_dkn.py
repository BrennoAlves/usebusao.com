import asyncio
import logging
from app.scrapers.dkn import DKNScraper

logging.basicConfig(level=logging.INFO)

async def main():
    async with DKNScraper(
        empresa_id=2,  # Dummy ID for testing
        empresa_slug="dkn",
        base_url="https://dkntransporte.com.br/horarios"
    ) as scraper:
        try:
            data = await scraper.scrape_all()
            print(f"Found {len(data['rotas'])} routes.")
            for r in data['rotas']:
                print(f"Rota: {r['numero']} - {r['nome']}")
                horarios = data['horarios'].get(r['numero'], [])
                print(f"  Horarios: {len(horarios)}")
                if horarios:
                    print(f"  Exemplo: {horarios[0]}")
        except Exception as e:
            logging.error(f"Error test: {e}")


if __name__ == "__main__":
    asyncio.run(main())
