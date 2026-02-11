"""Reprocess dirty route observations through the Gemini AI pipeline.

Identifies routes with raw/unclean observations (containing HTML, links,
phone numbers, etc.) and reprocesses them via GeminiService.

Usage:
    python -m scripts.maintenance.reprocess_observations
    python -m scripts.maintenance.reprocess_observations --dry-run
"""
import asyncio
import re
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import get_sync_database_url
from app.models import Rota
from app.services.gemini_service import GeminiService

# Patterns that indicate unclean observations
DIRTY_PATTERNS = [
    r'<br\s*/?>',
    r'<[^>]+>',
    r'(?i)www\.',
    r'(?i)https?://',
    r'(?i)\bTELS?\.\s*:',
    r'(?i)\bE-?MAIL\s*:',
    r'(?i)\bSITE\s*:',
    r'@\w+\.',
    r'\.com\.br',
    r'(?i)clique\s+aqui',
    r'(?i)acesse\s+o\s+link',
]


def is_dirty(text: str) -> list[str]:
    """Check if observation text contains dirty patterns. Returns matched patterns."""
    if not text:
        return []
    matches = []
    for pattern in DIRTY_PATTERNS:
        if re.search(pattern, text):
            matches.append(pattern)
    return matches


async def reprocess(dry_run: bool = False):
    db_url = get_sync_database_url()
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()

    gemini = GeminiService()

    try:
        routes = db.query(Rota).filter(Rota.ativa == True, Rota.observacoes != None).all()

        dirty_routes = []
        for route in routes:
            matches = is_dirty(route.observacoes)
            if matches:
                dirty_routes.append((route, matches))

        if not dirty_routes:
            print("Nenhuma rota com observacoes sujas encontrada.")
            return

        print(f"Encontradas {len(dirty_routes)} rotas com observacoes sujas:\n")
        for route, matches in dirty_routes:
            print(f"  [{route.id}] {route.numero} - {route.nome}")
            print(f"       Patterns: {', '.join(matches)}")
            preview = route.observacoes[:120].replace('\n', ' ')
            print(f"       Preview: {preview}...")
            print()

        if dry_run:
            print("--dry-run: nenhuma alteracao feita.")
            return

        print(f"\nReprocessando {len(dirty_routes)} rotas via Gemini...\n")
        for route, _ in dirty_routes:
            print(f"  [{route.id}] {route.numero} - {route.nome}")
            print(f"    ANTES: {route.observacoes[:100].replace(chr(10), ' ')}...")

            result = await gemini.processar_observacoes(route.observacoes)

            if result and result != route.observacoes:
                route.observacoes = result
                print(f"    DEPOIS: {result[:100].replace(chr(10), ' ')}...")
                print(f"    -> Atualizado!")
            else:
                print(f"    -> Sem mudanca (Gemini retornou igual ou falhou)")
            print()

        db.commit()
        print("Concluido! Observacoes atualizadas no banco.")

    except Exception as e:
        print(f"Erro: {e}")
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv
    asyncio.run(reprocess(dry_run=dry_run))
