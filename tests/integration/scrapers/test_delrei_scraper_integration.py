#!/usr/bin/env python3
"""
Test script for Del Rei scraper.

Run with: python -m pytest tests/scrapers/test_delrei_scraper.py -v

Requirements:
    pip install playwright
    playwright install chromium
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.scrapers.delrei import DelReiScraper


@pytest.mark.integration
@pytest.mark.live_scraper
@pytest.mark.asyncio
async def test_delrei_scraper():
    """Test the Del Rei scraper can fetch routes and schedules."""
    scraper = DelReiScraper(
        empresa_id=1, empresa_slug="viacao-del-rei", base_url="https://viacaodelrei.com.br/linhas/"
    )

    try:
        async with scraper:
            result = await scraper.scrape_all()
    except PlaywrightError as exc:
        error_message = str(exc).lower()
        if (
            "permission denied" in error_message
            or "machportrendezvous" in error_message
            or "target page, context or browser has been closed" in error_message
        ):
            pytest.skip("Ambiente atual não permite abrir Chromium headless (limitação local).")
        raise

    # Verify structure
    assert "rotas" in result
    assert "horarios" in result
    assert "errors" in result

    # Verify we got some routes
    assert len(result["rotas"]) > 0, "Should find at least one route"

    # Verify route structure
    for rota in result["rotas"]:
        assert "numero" in rota
        assert "nome" in rota


async def run_manual_test():
    """Manual test function for standalone execution."""
    print("=" * 60)
    print("Testing Del Rei Scraper")
    print("=" * 60)
    print()

    scraper = DelReiScraper(
        empresa_id=1, empresa_slug="viacao-del-rei", base_url="https://viacaodelrei.com.br/linhas/"
    )

    print(f"Base URL: {scraper.base_url}")
    print(f"Started at: {datetime.now().isoformat()}")
    print()

    try:
        async with scraper:
            print("Fetching main page...")
            result = await scraper.scrape_all()

        print()
        print("=" * 60)
        print("RESULTS")
        print("=" * 60)
        print()

        print(f"Routes found: {len(result['rotas'])}")
        print(f"Errors: {len(result['errors'])}")
        print()

        if result["rotas"]:
            print("Routes:")
            print("-" * 40)
            for rota in result["rotas"]:
                print(f"  {rota['numero']} - {rota['nome']}")
                if rota.get("origem") and rota.get("destino"):
                    print(f"       {rota['origem']} -> {rota['destino']}")
                if rota.get("url"):
                    print(f"       URL: {rota['url']}")
                print()

        if result["horarios"]:
            print()
            print("Schedules:")
            print("-" * 40)
            dias = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sab", "Dom"]
            for numero, horarios in result["horarios"].items():
                print(f"\n  Route {numero}: {len(horarios)} schedules")
                # Group by day
                by_day: dict[int, list[str]] = {}
                for h in horarios:
                    dia = h["dia_semana"]
                    if dia not in by_day:
                        by_day[dia] = []
                    by_day[dia].append(h["hora"])

                for dia in sorted(by_day.keys()):
                    times = sorted(set(by_day[dia]))
                    print(
                        f"    {dias[dia]}: {', '.join(times[:10])}"
                        + (" ..." if len(times) > 10 else "")
                    )

        if result["errors"]:
            print()
            print("Errors:")
            print("-" * 40)
            for error in result["errors"]:
                print(f"  - {error}")

        # Save full results to JSON
        output_file = Path(__file__).parent.parent.parent / "delrei_scraper_results.json"
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print()
        print(f"Full results saved to: {output_file}")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback

        traceback.print_exc()
        return False

    print()
    print("=" * 60)
    print("Test completed successfully!")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = asyncio.run(run_manual_test())
    sys.exit(0 if success else 1)
