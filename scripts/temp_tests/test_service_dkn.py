import asyncio
import sys
from pathlib import Path
import logging

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.services.scraper_service import ScraperService
from app.database import init_db

logging.basicConfig(level=logging.INFO)

async def main():
    await init_db()
    service = ScraperService()
    print("Scraping DKN (ID 2)...")
    result = await service.scrape_empresa(2)
    print(f"Result: {result}")

if __name__ == "__main__":
    asyncio.run(main())
