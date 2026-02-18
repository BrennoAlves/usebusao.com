#!/usr/bin/env python3
"""Deploy automatizado legado (recomendado usar safe_pull_deploy no servidor)."""
import subprocess
import sys

# --- CONFIGURAÇÃO ---
SSH_HOST = "usebusao"
REMOTE_DIR = "~/horariobus" # Ajuste se necessário, assumindo padrão
REMOTE_VENV = ".venv/bin/activate"

def run_command(command, cwd=None, shell=True, env=None):
    """Executa um comando no terminal e retorna sucesso/falha."""
    print(f"🔄 Executando: {command}")
    try:
        result = subprocess.run(
            command, 
            cwd=cwd, 
            shell=shell, 
            check=True, 
            text=True, 
            capture_output=False, # Deixar output visível pro usuário
            env=env
        )
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Erro ao executar: {command}")
        return False

def run_local_tests():
    print("\n🧪 --- 1. Rodando Testes Locais ---")
    cmd = '.venv/bin/pytest tests/unit tests/integration -m "not live_scraper"'
    if not run_command(cmd):
        print("❌ Testes locais falharam! Abortando deploy.")
        sys.exit(1)
    print("✅ Testes locais passaram.")

def git_push():
    print("\n⬆️ --- 2. Enviando código (Git Push) ---")
    if not run_command("git push"):
        print("❌ Git push falhou! Verifique conexão ou conflitos.")
        sys.exit(1)
    print("✅ Código enviado para o repositório remoto.")

def deploy_remote():
    print(f"\n🚀 --- 3. Deploy Remoto em {SSH_HOST} ---")

    remote_cmds = [
        f"cd {REMOTE_DIR}",
        f"source {REMOTE_VENV}",
        "python -m scripts.ops.safe_pull_deploy"
    ]
    
    full_remote_cmd = " && ".join(remote_cmds)
    
    ssh_cmd = f"ssh {SSH_HOST} 'bash -c \"{full_remote_cmd}\"'"
    
    if not run_command(ssh_cmd):
        print("❌ Deploy remoto falhou!")
        sys.exit(1)
        
    print("✅ Deploy remoto concluído com sucesso!")

def main():
    print("🚀 Iniciando Script de Deploy Automatizado")
    print("------------------------------------------")

    run_local_tests()
    git_push()
    deploy_remote()

    print("\n🎉 SUCCESSO! Deploy finalizado.")

if __name__ == "__main__":
    main()
