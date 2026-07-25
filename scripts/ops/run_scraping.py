#!/usr/bin/env python3
"""
Executa o scraping e persiste no banco.

Sem argumento roda todas as empresas ativas; com um slug roda só aquela —
mesmo caminho do scheduler e do gatilho manual do admin, ou seja, com diff
(`compare_and_update_horarios`) e histórico de `MudancaHorario` preservado.

A empresa precisa existir: quem cria é `scripts/seeding/seed_<empresa>.py`.

Uso:
    python -m scripts.ops.run_scraping
    python -m scripts.ops.run_scraping viacao-del-rei
"""

import asyncio
import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sqlalchemy import select

from app.database import AsyncSessionLocal, init_db
from app.models import Empresa
from app.services.scheduler import executar_scraping


async def _resolver_empresa_id(slug: str) -> int:
    """Traduz slug em ID, abortando com mensagem útil se a empresa não existe."""
    async with AsyncSessionLocal() as db:
        empresa_id = (
            await db.execute(select(Empresa.id).where(Empresa.slug == slug))
        ).scalar_one_or_none()

    if empresa_id is None:
        sys.exit(f"Empresa '{slug}' não encontrada. Rode antes: python -m scripts.seeding.seed_*")
    return empresa_id


async def main(slug: str | None = None) -> None:
    """Executa o scraping (todas as empresas ativas ou só a do slug) e exibe o resultado."""
    print("=" * 60)
    print(f"Running Scraping — {slug or 'todas as empresas ativas'}")
    print("=" * 60)
    print()

    print("Initializing database...")
    await init_db()

    empresa_id = await _resolver_empresa_id(slug) if slug else None

    print("Starting scraping...")
    print()

    results = await executar_scraping(empresa_id)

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
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
