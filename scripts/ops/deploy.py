#!/usr/bin/env python3
import subprocess
import sys
import time

# --- CONFIGURAÇÃO ---
SSH_HOST = "usebusao"
REMOTE_DIR = "~/horariobus" # Ajuste se necessário, assumindo padrão
REMOTE_VENV = ".venv/bin/activate" # Assumindo venv padrão
RESTART_COMMAND = "sudo systemctl restart usebusao" # Ajuste conforme seu setup real (systemd, pm2, docker)
# Se não usar systemd, talvez: "pkill -f uvicorn && nohup uvicorn app.main:app --host 0.0.0.0 --port 8000 &"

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
    # Usa o python do venv local se existir, senão o do sistema
    cmd = ".venv/bin/pytest tests" 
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
    
    # Comandos para rodar no servidor
    # 1. Pull
    # 2. Install requirements (opcional, mas bom garantir)
    # 3. Restart
    # 4. Test (Sanity check simples via curl local no server ou pytest remoto)
    
    remote_cmds = [
        f"cd {REMOTE_DIR}",
        "git pull",
        f"source {REMOTE_VENV} && pip install -r requirements.txt", # Garante deps novas
        RESTART_COMMAND,
        "sleep 5", # Espera servidor subir
        f"source {REMOTE_VENV} && pytest tests/test_api_sanity.py" # Roda testes leves lá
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
    
    # Validações prévias
    # O usuário já deve ter feito commit. Vamos checar se tem algo staged nao commitado?
    # Não, o usuário disse que já faz o commit.
    
    run_local_tests()
    git_push()
    deploy_remote()
    
    print("\n🎉 SUCCESSO! Deploy finalizado.")

if __name__ == "__main__":
    main()
