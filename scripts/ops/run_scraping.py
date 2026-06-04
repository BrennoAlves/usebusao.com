#!/usr/bin/env python3
"""
Script to run full scraping and persist to database.

Run with: python -m scripts.run_scraping
"""

import asyncio
import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.database import init_db
from app.services.scraper_service import ScraperService


async def main() -> None:
    """Run scraping for all active companies."""
    print("=" * 60)
    print("Running Full Scraping")
    print("=" * 60)
    print()

    # Initialize database
    print("Initializing database...")
    await init_db()

    # Run scraper service
    print("Starting scraping...")
    print()

    service = ScraperService()
    results = await service.scrape_all_empresas()

    print()
    print("=" * 60)
    print("RESULTS")
    print("=" * 60)
    print()
    print(f"Success: {results['success']}")
    print(f"Errors: {results['errors']}")
    print()

    for detail in results["details"]:
        status = "OK" if detail["success"] else "FAILED"
        print(f"[{status}] {detail['empresa_slug']}")
        if detail["success"]:
            print(f"    Routes updated: {detail['rotas_updated']}")
            print(f"    Schedule changes: {detail['horarios_updated']}")
        else:
            print(f"    Error: {detail.get('error', 'Unknown')}")
        print()

    print("=" * 60)
    print("Done!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
