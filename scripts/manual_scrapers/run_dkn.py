#!/usr/bin/env python3
"""
Script para popular o banco de dados com os dados da DKN Transporte.

Este script:
1. Cria a empresa (se nao existir)
2. Executa o scraper para coletar rotas e horarios
3. Salva tudo no banco de dados

Uso: python -m scripts.manual_scrapers.run_dkn
"""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, init_db
from app.models import Empresa
from app.scrapers.dkn import DKNScraper


async def criar_empresa(db: AsyncSession) -> Empresa:
    """Cria ou retorna a empresa DKN Transporte."""
    query = select(Empresa).where(Empresa.slug == "dkn-transporte")
    result = await db.execute(query)
    empresa = result.scalar_one_or_none()

    if empresa:
        print(f"Empresa 'DKN Transporte' ja existe (ID: {empresa.id})")
        return empresa

    empresa = Empresa(
        nome="DKN Transporte",
        slug="dkn-transporte",
        site_url="https://dkntransporte.com.br/horarios",
        ativa=True,
    )
    db.add(empresa)
    await db.commit()
    await db.refresh(empresa)
    print(f"Empresa 'DKN Transporte' criada (ID: {empresa.id})")
    return empresa


async def popular_banco() -> tuple[int, int]:
    """Executa o scraper e popula o banco de dados."""
    print("=" * 60)
    print("POPULAR BANCO DE DADOS - DKN TRANSPORTE")
    print("=" * 60)
    print()

    # Inicializar banco
    print("Inicializando banco de dados...")
    await init_db()

    async with AsyncSessionLocal() as db:
        # Criar/obter empresa
        empresa = await criar_empresa(db)

        # Executar scraper
        print("\nExecutando scraper...")
        scraper = DKNScraper(
            empresa_id=empresa.id,
            empresa_slug=empresa.slug,
            base_url=empresa.site_url,
        )

        # Inicializar serviço de atualização segura
        from app.services.update_manager import RouteUpdateService
        update_service = RouteUpdateService(db, empresa)

        async with scraper:
            resultado = await scraper.scrape_all()

        rotas_data = resultado.get("rotas", [])
        horarios_data = resultado.get("horarios", {})

        print(f"\nDados coletados:")
        print(f"  - Rotas: {len(rotas_data)}")
        print(f"  - Horarios por rota: {len(horarios_data)}")

        success_count = 0
        skip_count = 0
        total_horarios = 0

        # Processar cada rota individualmente com validação
        for rota_data in rotas_data:
            numero = rota_data.get("numero")
            horarios = horarios_data.get(numero, [])

            print(f"  ...Processando Rota {numero} ({len(horarios)} horarios)...", end="")

            # Tentar atualizar de forma segura
            updated = await update_service.update_route(rota_data, horarios)

            if updated:
                print(" OK")
                success_count += 1
                total_horarios += len(horarios)
            else:
                print(" IGNORADO (Erro/Segurança)")
                skip_count += 1

        # Atualizar ultima atualizacao da empresa
        empresa.ultima_atualizacao = datetime.now(timezone.utc)

        await db.commit()

        print()
        print("=" * 60)
        print("RESULTADO FINAL")
        print("=" * 60)
        print(f"Rotas Atualizadas/Criadas: {success_count}")
        print(f"Rotas Ignoradas (Protegidas): {skip_count}")
        print(f"Horarios Validados: {total_horarios}")
        print(f"Empresa atualizada: {empresa.nome}")

        return success_count, total_horarios


if __name__ == "__main__":
    try:
        rotas, horarios = asyncio.run(popular_banco())
        print("Banco de dados populado com sucesso!")
        sys.exit(0)
    except Exception as e:
        print(f"ERRO: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
