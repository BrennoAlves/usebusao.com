#!/usr/bin/env python3
"""
Script para popular o banco de dados com os dados da Viação Presidente.

Este script:
1. Cria a empresa (se não existir)
2. Executa o scraper para coletar rotas e horários
3. Salva tudo no banco de dados

Uso: python -m scripts.manual_scrapers.run_presidente
"""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

# Adicionar diretório raiz ao path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, init_db
from app.models import Empresa, Rota, Horario
from app.scrapers.presidente import PresidenteScraper


async def criar_empresa(db: AsyncSession) -> Empresa:
    """Cria ou retorna a empresa Viação Presidente."""
    query = select(Empresa).where(Empresa.slug == "viacao-presidente")
    result = await db.execute(query)
    empresa = result.scalar_one_or_none()

    if empresa:
        print(f"Empresa 'Viação Presidente' já existe (ID: {empresa.id})")
        return empresa

    empresa = Empresa(
        nome="Viação Presidente",
        slug="viacao-presidente",
        site_url="https://presidentesjdr.com.br/",
        ativa=True,
    )
    db.add(empresa)
    await db.commit()
    await db.refresh(empresa)
    print(f"Empresa 'Viação Presidente' criada (ID: {empresa.id})")
    return empresa


async def popular_banco() -> tuple[int, int]:
    """Executa o scraper e popula o banco de dados."""
    print("=" * 60)
    print("POPULAR BANCO DE DADOS - VIAÇÃO PRESIDENTE")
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
        scraper = PresidenteScraper(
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
        print(f"  - Horários por rota: {len(horarios_data)}")

        success_count = 0
        skip_count = 0
        total_horarios = 0

        # Processar cada rota individualmente com validação
        for rota_data in rotas_data:
            numero = rota_data.get("numero")

            # Ignorar links que apontem para outros domínios
            url = rota_data.get("url", "")
            if "viacaodelrei" in url.lower():
                print(f"  [SKIP] Rota {numero}: Operada por Del Rei")
                continue

            horarios = horarios_data.get(numero, [])

            print(f"  ...Processando Rota {numero} ({len(horarios)} horários)...", end="")

            # Tentar atualizar de forma segura
            updated = await update_service.update_route(rota_data, horarios)

            if updated:
                print(" OK")
                success_count += 1
                total_horarios += len(horarios)
            else:
                print(" IGNORADO (Erro/Segurança)")
                skip_count += 1

        # Atualizar última atualização da empresa
        empresa.ultima_atualizacao = datetime.now(timezone.utc)

        await db.commit()

        print()
        print("=" * 60)
        print("RESULTADO FINAL")
        print("=" * 60)
        print(f"Rotas Atualizadas/Criadas: {success_count}")
        print(f"Rotas Ignoradas (Protegidas): {skip_count}")
        print(f"Horários Validados: {total_horarios}")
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
