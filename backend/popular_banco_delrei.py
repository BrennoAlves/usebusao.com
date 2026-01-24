#!/usr/bin/env python3
"""
Script para popular o banco de dados com os dados da Viação Del Rei.

Este script:
1. Cria a empresa (se não existir)
2. Executa o scraper para coletar rotas e horários
3. Salva tudo no banco de dados

Uso: python popular_banco_delrei.py
"""
import asyncio
import sys
from datetime import datetime, time, timezone

sys.path.insert(0, ".")

from sqlalchemy import select, delete
from app.database import AsyncSessionLocal, init_db
from app.models import Empresa, Rota, Horario
from app.scrapers.delrei import DelReiScraper


async def criar_empresa(db) -> Empresa:
    """Cria ou retorna a empresa Viação Del Rei."""
    query = select(Empresa).where(Empresa.slug == "viacao-del-rei")
    result = await db.execute(query)
    empresa = result.scalar_one_or_none()

    if empresa:
        print(f"Empresa 'Viação Del Rei' já existe (ID: {empresa.id})")
        return empresa

    empresa = Empresa(
        nome="Viação Del Rei",
        slug="viacao-del-rei",
        site_url="https://viacaodelrei.com.br/linhas/",
        ativa=True,
    )
    db.add(empresa)
    await db.commit()
    await db.refresh(empresa)
    print(f"Empresa 'Viação Del Rei' criada (ID: {empresa.id})")
    return empresa


async def limpar_dados_antigos(db, empresa_id: int):
    """Remove rotas e horários antigos da empresa."""
    # Primeiro, pegar IDs das rotas
    query = select(Rota.id).where(Rota.empresa_id == empresa_id)
    result = await db.execute(query)
    rota_ids = [r[0] for r in result.fetchall()]

    if rota_ids:
        # Deletar horários das rotas
        await db.execute(delete(Horario).where(Horario.rota_id.in_(rota_ids)))
        # Deletar rotas
        await db.execute(delete(Rota).where(Rota.empresa_id == empresa_id))
        await db.commit()
        print(f"Dados antigos removidos: {len(rota_ids)} rotas")


async def popular_banco():
    """Executa o scraper e popula o banco de dados."""
    print("=" * 60)
    print("POPULAR BANCO DE DADOS - VIAÇÃO DEL REI")
    print("=" * 60)
    print()

    # Inicializar banco
    print("Inicializando banco de dados...")
    await init_db()

    async with AsyncSessionLocal() as db:
        # Criar/obter empresa
        empresa = await criar_empresa(db)

        # Limpar dados antigos
        print("\nLimpando dados antigos...")
        await limpar_dados_antigos(db, empresa.id)

        # Executar scraper
        print("\nExecutando scraper...")
        scraper = DelReiScraper(
            empresa_id=empresa.id,
            empresa_slug=empresa.slug,
            base_url=empresa.site_url,
        )

        async with scraper:
            resultado = await scraper.scrape_all()

        rotas_data = resultado.get("rotas", [])
        horarios_data = resultado.get("horarios", {})

        print(f"\nDados coletados:")
        print(f"  - Rotas: {len(rotas_data)}")
        print(f"  - Horários por rota: {len(horarios_data)}")

        # Filtrar rotas que não são DKN e têm horários
        rotas_validas = []
        for rota in rotas_data:
            url = rota.get("url", "")
            numero = rota.get("numero")
            horarios = horarios_data.get(numero, [])

            if "dkntransporte" in url:
                print(f"  [SKIP] Rota {numero}: Operada por DKN")
                continue

            if not horarios:
                print(f"  [SKIP] Rota {numero}: Sem horários")
                continue

            rotas_validas.append(rota)

        print(f"\nRotas válidas para inserção: {len(rotas_validas)}")

        # Inserir rotas e horários
        total_horarios = 0
        for rota_data in rotas_validas:
            numero = rota_data.get("numero")

            # Criar rota
            rota = Rota(
                empresa_id=empresa.id,
                numero=numero,
                nome=rota_data.get("nome", f"Linha {numero}"),
                origem=rota_data.get("origem"),
                destino=rota_data.get("destino"),
                tipo=rota_data.get("tipo", "urbano"),
                descricao=rota_data.get("descricao"),
                ativa=True,
            )
            db.add(rota)
            await db.flush()  # Para obter o ID

            # Inserir horários
            horarios = horarios_data.get(numero, [])
            for h in horarios:
                hora_str = h.get("hora", "00:00")
                hora_parts = hora_str.split(":")
                hora_obj = time(int(hora_parts[0]), int(hora_parts[1]))

                horario = Horario(
                    rota_id=rota.id,
                    dia_semana=h.get("dia_semana", 0),
                    hora=hora_obj,
                    observacao=h.get("observacao"),
                )
                db.add(horario)
                total_horarios += 1

            print(f"  [OK] Rota {numero}: {rota.nome} ({len(horarios)} horários)")

        # Atualizar última atualização da empresa
        empresa.ultima_atualizacao = datetime.now(timezone.utc)

        await db.commit()

        print()
        print("=" * 60)
        print("RESULTADO FINAL")
        print("=" * 60)
        print(f"Rotas inseridas: {len(rotas_validas)}")
        print(f"Horários inseridos: {total_horarios}")
        print(f"Empresa atualizada: {empresa.nome}")
        print()

        return len(rotas_validas), total_horarios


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
