#!/usr/bin/env python3
"""
Seed script to add Viação Del Rei to the database.

Run with: python seed_delrei.py
"""
import asyncio
import sys
sys.path.insert(0, ".")

from sqlalchemy import select
from app.database import AsyncSessionLocal, init_db
from app.models import Empresa


async def seed_delrei():
    """Add Viação Del Rei to the database."""

    # Initialize database (create tables if needed)
    await init_db()

    async with AsyncSessionLocal() as db:
        # Check if already exists
        query = select(Empresa).where(Empresa.slug == "viacao-del-rei")
        result = await db.execute(query)
        existing = result.scalar_one_or_none()

        if existing:
            print(f"Empresa 'Viação Del Rei' already exists with ID {existing.id}")
            return existing.id

        # Create the empresa
        empresa = Empresa(
            nome="Viação Del Rei",
            slug="viacao-del-rei",
            site_url="https://viacaodelrei.com.br/linhas/",
            ativa=True,
        )
        db.add(empresa)
        await db.commit()
        await db.refresh(empresa)

        print(f"Created empresa 'Viação Del Rei' with ID {empresa.id}")
        return empresa.id


if __name__ == "__main__":
    empresa_id = asyncio.run(seed_delrei())
    print(f"\nDone! Empresa ID: {empresa_id}")
    print("\nNext steps:")
    print("1. Install Playwright browsers: playwright install chromium")
    print("2. Run the scraper test: python test_delrei_scraper.py")
    print("3. Or trigger via admin API: curl -X POST -H 'X-API-Key: your-key' http://localhost:8000/admin/api/scraping/trigger")
