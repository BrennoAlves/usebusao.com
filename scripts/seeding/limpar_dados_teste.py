"""Script para limpar dados de teste e logs antigos do banco."""
import asyncio
from sqlalchemy import text
from app.database import AsyncSessionLocal
from app.models import ProblemaRota, LogExecucao, Acesso, MudancaHorario

async def limpar_dados():
    """Remove reportes, logs de execução, acessos e mudanças de horário."""
    print("🧹 Iniciando limpeza de dados de teste...")
    
    async with AsyncSessionLocal() as db:
        # 1. Limpar Reportes de Erros
        print("🗑️  Apagando Problemas de Rotas (Reports)...", end=" ")
        try:
            await db.execute(text("DELETE FROM problemas_rota"))
            print("OK")
        except Exception as e:
            print(f"Skipped (Tabela não existe ou erro: {e})")

        # 2. Limpar Logs de Execução (Scraping)
        print("🗑️  Apagando Logs de Execução...", end=" ")
        try:
            await db.execute(text("DELETE FROM logs_execucao"))
            print("OK")
        except Exception as e:
            print(f"Skipped ({e})")

        # 3. Limpar Acessos (Analytics)
        print("🗑️  Apagando Estatísticas de Acesso...", end=" ")
        try:
            await db.execute(text("DELETE FROM acessos"))
            print("OK")
        except Exception as e:
            print(f"Skipped ({e})")
        
        # 4. Opcional: Mudanças de Horário (Histórico)
        # print("🗑️  Apagando Histórico de Mudanças...", end=" ")
        # await db.execute(text("DELETE FROM mudancas_horarios"))
        # print("OK")

        # Login attempts e sessões são em memória, então basta reiniciar o servidor.
        
        await db.commit()
        print("\n✅ Limpeza concluída com sucesso! As rotas e horários foram preservados.")
        print("⚠️  Recomendado reiniciar o servidor para limpar sessões de admin em memória.")

if __name__ == "__main__":
    confirm = input("Tem certeza que deseja apagar TODOS os logs, acessos e reports? (s/N): ")
    if confirm.lower() == 's':
        asyncio.run(limpar_dados())
    else:
        print("Operação cancelada.")
