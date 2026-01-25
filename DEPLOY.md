# Guia de Deploy - UseBusao

Guia completo para o primeiro deploy do UseBusao na Oracle Cloud (Always Free Tier).

---

## Sumario

1. [Pre-requisitos](#1-pre-requisitos)
2. [Criar Instancia Oracle Cloud](#2-criar-instancia-oracle-cloud)
3. [Configurar SSH](#3-configurar-ssh)
4. [Preparar o Servidor](#4-preparar-o-servidor)
5. [Instalar Dependencias](#5-instalar-dependencias)
6. [Clonar e Configurar o Projeto](#6-clonar-e-configurar-o-projeto)
7. [Configurar Variaveis de Ambiente](#7-configurar-variaveis-de-ambiente)
8. [Configurar Systemd](#8-configurar-systemd)
9. [Configurar Nginx (Reverse Proxy)](#9-configurar-nginx-reverse-proxy)
10. [Configurar HTTPS com Certbot](#10-configurar-https-com-certbot)
11. [Configurar GitHub Actions](#11-configurar-github-actions)
12. [Verificacao Final](#12-verificacao-final)
13. [Manutencao](#13-manutencao)

---

## 1. Pre-requisitos

### Na sua maquina local:
- Git instalado
- Conta no GitHub com o repositorio do projeto
- Chave SSH gerada (`ssh-keygen -t ed25519`)

### Na Oracle Cloud:
- Conta Oracle Cloud (Always Free Tier)
- Dominio registrado (ex: `usebusao.app`) - opcional para HTTPS

---

## 2. Criar Instancia Oracle Cloud

### 2.1 Acessar Console Oracle Cloud

1. Acesse: https://cloud.oracle.com
2. Faca login na sua conta
3. Va para: **Compute > Instances > Create Instance**

### 2.2 Configurar a Instancia

| Campo | Valor Recomendado |
|-------|-------------------|
| Name | `usebusao-prod` |
| Image | Ubuntu 22.04 (Always Free eligible) |
| Shape | VM.Standard.E2.1.Micro (Always Free) |
| OCPU | 1 |
| Memory | 1 GB |
| Boot Volume | 50 GB |

### 2.3 Configurar Rede

1. Em **Networking**, mantenha a VCN padrao ou crie uma nova
2. Anote o **Public IP** apos criar a instancia

### 2.4 Adicionar Chave SSH

1. Em **Add SSH keys**, selecione **Paste public keys**
2. Cole o conteudo de `~/.ssh/id_ed25519.pub`

### 2.5 Liberar Portas no Security List

1. Va para **Networking > Virtual Cloud Networks**
2. Clique na VCN da instancia
3. Clique em **Security Lists > Default Security List**
4. Adicione **Ingress Rules**:

| Source CIDR | Protocol | Port | Descricao |
|-------------|----------|------|-----------|
| 0.0.0.0/0 | TCP | 80 | HTTP |
| 0.0.0.0/0 | TCP | 443 | HTTPS |
| 0.0.0.0/0 | TCP | 22 | SSH |

---

## 3. Configurar SSH

### 3.1 Testar Conexao

```bash
ssh ubuntu@<IP_DO_SERVIDOR>
```

### 3.2 Configurar Alias (opcional)

Adicione ao `~/.ssh/config`:

```
Host usebusao
    HostName <IP_DO_SERVIDOR>
    User ubuntu
    IdentityFile ~/.ssh/id_ed25519
```

Agora pode conectar com:
```bash
ssh usebusao
```

---

## 4. Preparar o Servidor

### 4.1 Atualizar Sistema

```bash
sudo apt update && sudo apt upgrade -y
```

### 4.2 Configurar Firewall (iptables)

O Oracle Cloud usa iptables por padrao:

```bash
# Liberar portas HTTP/HTTPS
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT

# Salvar regras
sudo netfilter-persistent save
```

### 4.3 Configurar Timezone

```bash
sudo timedatectl set-timezone America/Sao_Paulo
```

---

## 5. Instalar Dependencias

### 5.1 Python 3.11+

```bash
# Adicionar repositorio deadsnakes (para Python mais recente)
sudo add-apt-repository ppa:deadsnakes/ppa -y
sudo apt update

# Instalar Python 3.11
sudo apt install python3.11 python3.11-venv python3.11-dev -y

# Verificar instalacao
python3.11 --version
```

### 5.2 Outras dependencias

```bash
# Git, Nginx, Certbot
sudo apt install git nginx certbot python3-certbot-nginx -y

# Dependencias para Playwright (scraping)
sudo apt install libgbm1 libatk1.0-0 libatk-bridge2.0-0 libcups2 libxkbcommon0 \
    libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libpango-1.0-0 libcairo2 \
    libasound2 libatspi2.0-0 -y
```

---

## 6. Clonar e Configurar o Projeto

### 6.1 Clonar Repositorio

```bash
cd ~
git clone https://github.com/SEU_USUARIO/usebusao.git
cd usebusao

# Mudar para branch de producao
git checkout prod
```

### 6.2 Criar Ambiente Virtual

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

### 6.3 Instalar Dependencias Python

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 6.4 Instalar Playwright

```bash
playwright install chromium
playwright install-deps chromium
```

### 6.5 Executar Migrations

```bash
alembic upgrade head
```

---

## 7. Configurar Variaveis de Ambiente

### 7.1 Gerar Chaves Seguras

```bash
# Gerar ADMIN_API_KEY (32 bytes hex)
openssl rand -hex 32

# Gerar IP_HASH_SALT (16 bytes hex)
openssl rand -hex 16
```

### 7.2 Criar Arquivo .env

```bash
cp .env.production .env
nano .env
```

### 7.3 Editar Configuracoes

```env
# Aplicacao
DEBUG=false
APP_NAME=UseBusao
APP_VERSION=1.0.0

# Banco de dados
DATABASE_URL=sqlite+aiosqlite:///./usebusao.db

# API - IMPORTANTE: Colocar seu dominio
CORS_ORIGINS=["https://usebusao.app","https://www.usebusao.app"]

# Rate limiting
RATE_LIMIT_REQUESTS=100
RATE_LIMIT_WINDOW=60

# Scraping
SCRAPER_TIMEOUT=30
SCRAPER_RETRY_ATTEMPTS=3
SCRAPER_USER_AGENT=UseBusao/1.0 (+https://usebusao.app)

# Scheduler
SCHEDULER_ENABLED=true
SCRAPING_CRON_DAY=*
SCRAPING_CRON_HOUR=2
SCRAPING_CRON_MINUTE=0

# Admin - SUBSTITUA pelo valor gerado
ADMIN_API_KEY=COLE_AQUI_O_VALOR_GERADO_COM_openssl_rand_hex_32

# Privacy - SUBSTITUA pelo valor gerado
IP_HASH_SALT=COLE_AQUI_O_VALOR_GERADO_COM_openssl_rand_hex_16

# Keep-alive
KEEP_ALIVE_INTERVAL=600
```

### 7.4 Proteger Arquivo .env

```bash
chmod 600 .env
```

---

## 8. Configurar Systemd

### 8.1 Copiar Arquivo de Servico

```bash
sudo cp deploy/usebusao.service /etc/systemd/system/
```

### 8.2 Recarregar Systemd

```bash
sudo systemctl daemon-reload
```

### 8.3 Habilitar e Iniciar Servico

```bash
sudo systemctl enable usebusao
sudo systemctl start usebusao
```

### 8.4 Verificar Status

```bash
sudo systemctl status usebusao
```

Saida esperada:
```
● usebusao.service - UseBusao - Sistema de Horarios de Onibus
     Loaded: loaded (/etc/systemd/system/usebusao.service; enabled)
     Active: active (running)
```

### 8.5 Ver Logs

```bash
# Logs em tempo real
sudo journalctl -u usebusao -f

# Ultimas 100 linhas
sudo journalctl -u usebusao -n 100
```

---

## 9. Configurar Nginx (Reverse Proxy)

### 9.1 Criar Configuracao

```bash
sudo nano /etc/nginx/sites-available/usebusao
```

### 9.2 Configuracao Nginx

```nginx
server {
    listen 80;
    server_name usebusao.app www.usebusao.app;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_cache_bypass $http_upgrade;
        proxy_read_timeout 300;
        proxy_connect_timeout 300;
    }

    # Arquivos estaticos (opcional, melhora performance)
    location /static/ {
        alias /home/ubuntu/usebusao/app/static/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }
}
```

### 9.3 Ativar Site

```bash
sudo ln -s /etc/nginx/sites-available/usebusao /etc/nginx/sites-enabled/

# Testar configuracao
sudo nginx -t

# Recarregar Nginx
sudo systemctl reload nginx
```

---

## 10. Configurar HTTPS com Certbot

### 10.1 Obter Certificado SSL

```bash
sudo certbot --nginx -d usebusao.app -d www.usebusao.app
```

### 10.2 Seguir Instrucoes

1. Insira seu email
2. Aceite os termos
3. Escolha redirecionar HTTP para HTTPS (opcao 2)

### 10.3 Verificar Renovacao Automatica

```bash
sudo certbot renew --dry-run
```

---

## 11. Configurar GitHub Actions

### 11.1 Gerar Chave SSH para Deploy

Na sua maquina local:

```bash
# Gerar chave especifica para deploy
ssh-keygen -t ed25519 -f ~/.ssh/usebusao_deploy -C "deploy@usebusao"

# Nao coloque senha (deixe vazio)
```

### 11.2 Adicionar Chave Publica ao Servidor

```bash
# Copiar chave publica
cat ~/.ssh/usebusao_deploy.pub

# No servidor, adicionar ao authorized_keys
ssh usebusao
echo "CHAVE_PUBLICA_AQUI" >> ~/.ssh/authorized_keys
```

### 11.3 Configurar Secrets no GitHub

1. Va para: **Settings > Secrets and variables > Actions**
2. Adicione os seguintes secrets:

| Secret | Valor |
|--------|-------|
| `ORACLE_HOST` | IP do servidor |
| `ORACLE_USER` | `ubuntu` |
| `ORACLE_SSH_KEY` | Conteudo de `~/.ssh/usebusao_deploy` (chave PRIVADA) |

### 11.4 Testar Deploy

```bash
# Na sua maquina local
git checkout prod
git push origin prod
```

O GitHub Actions vai:
1. Conectar via SSH no servidor
2. Fazer `git pull` da branch `prod`
3. Instalar dependencias
4. Reiniciar o servico

---

## 12. Verificacao Final

### 12.1 Checklist

- [ ] Aplicacao rodando: `curl http://localhost:8000/health`
- [ ] Nginx funcionando: `curl http://usebusao.app`
- [ ] HTTPS funcionando: `curl https://usebusao.app`
- [ ] Docs desabilitados: `curl https://usebusao.app/docs` (deve retornar 404)
- [ ] Admin acessivel: `https://usebusao.app/adoado/login`
- [ ] GitHub Actions configurado

### 12.2 Testar Autenticacao API

```bash
# Deve retornar 401 (nao autenticado)
curl -X POST https://usebusao.app/api/empresas \
  -H "Content-Type: application/json" \
  -d '{"nome":"Teste","slug":"teste"}'

# Com API Key deve funcionar
curl -X POST https://usebusao.app/api/empresas \
  -H "Content-Type: application/json" \
  -H "X-API-Key: SUA_ADMIN_API_KEY" \
  -d '{"nome":"Teste","slug":"teste"}'
```

### 12.3 Popular Banco (Primeira Vez)

```bash
# No servidor
cd ~/usebusao
source .venv/bin/activate

# Rodar script de seed
python scripts/seed_delrei.py

# Disparar scraping inicial
curl -X POST http://localhost:8000/adoado/api/scraping/trigger \
  -H "Cookie: admin_token=SEU_TOKEN"
```

---

## 13. Manutencao

### 13.1 Comandos Uteis

```bash
# Ver status do servico
sudo systemctl status usebusao

# Reiniciar aplicacao
sudo systemctl restart usebusao

# Ver logs da aplicacao
sudo journalctl -u usebusao -f

# Ver logs do Nginx
sudo tail -f /var/log/nginx/access.log
sudo tail -f /var/log/nginx/error.log

# Atualizar manualmente
cd ~/usebusao
git pull origin prod
source .venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart usebusao
```

### 13.2 Backup do Banco

```bash
# Criar backup
cp ~/usebusao/usebusao.db ~/backups/usebusao_$(date +%Y%m%d).db

# Agendar backup diario (crontab)
crontab -e
# Adicionar:
0 3 * * * cp ~/usebusao/usebusao.db ~/backups/usebusao_$(date +\%Y\%m\%d).db
```

### 13.3 Monitoramento

```bash
# Verificar uso de memoria
free -h

# Verificar uso de disco
df -h

# Verificar processos
htop
```

---

## Troubleshooting

### Aplicacao nao inicia

```bash
# Ver logs detalhados
sudo journalctl -u usebusao -n 50 --no-pager

# Testar manualmente
cd ~/usebusao
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 502 Bad Gateway (Nginx)

```bash
# Verificar se aplicacao esta rodando
curl http://localhost:8000/health

# Se nao estiver, reiniciar
sudo systemctl restart usebusao
```

### Certificado SSL expirado

```bash
sudo certbot renew
sudo systemctl reload nginx
```

### Permissao negada no .env

```bash
# Verificar permissoes
ls -la ~/usebusao/.env

# Corrigir
chmod 600 ~/usebusao/.env
chown ubuntu:ubuntu ~/usebusao/.env
```

---

## Arquitetura Final

```
Internet
    |
    v
[Oracle Cloud Security List]
    |
    v
[Nginx :80/:443] --HTTPS--> [Certbot SSL]
    |
    | proxy_pass
    v
[Uvicorn :8000]
    |
    v
[FastAPI App]
    |
    v
[SQLite DB]
```

---

**Ultima atualizacao:** Janeiro 2026
