# UseBusao

Sistema de horarios de onibus mobile-first com scraping automatico.

## Funcionalidades

- Consulta de horarios de onibus por empresa e rota
- Sistema de favoritos usando localStorage
- Deteccao automatica de mudancas nos horarios
- Scraping automatico diario (2h da madrugada)
- Dashboard administrativo com login seguro
- API REST completa com autenticacao

## Requisitos

- Python 3.11+
- SQLite (desenvolvimento) ou PostgreSQL (producao)

## Instalacao Local

1. Clone o repositorio:
```bash
git clone <repo-url>
cd usebusao
```

2. Crie e ative um ambiente virtual:
```bash
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# ou
.venv\Scripts\activate  # Windows
```

3. Instale as dependencias:
```bash
pip install -r requirements.txt
```

4. Crie o arquivo `.env`:
```bash
cp .env.example .env
# Edite o arquivo com suas configuracoes
```

5. Execute as migrations:
```bash
alembic upgrade head
```

6. Inicie o servidor:
```bash
uvicorn app.main:app --reload
```

## Estrutura do Projeto

```
usebusao/
├── .claude/              # Documentacao do projeto
├── .github/workflows/    # CI/CD (GitHub Actions)
├── alembic/              # Migrations do banco
├── app/
│   ├── models/           # Modelos SQLAlchemy
│   ├── routers/          # Endpoints da API
│   ├── schemas/          # Schemas Pydantic
│   ├── scrapers/         # Scrapers de sites
│   ├── services/         # Logica de negocio
│   ├── static/           # CSS, JS, imagens
│   ├── templates/        # Templates Jinja2
│   ├── main.py           # Entry point FastAPI
│   ├── config.py         # Configuracoes
│   └── database.py       # Conexao com banco
├── deploy/               # Arquivos de deploy
├── scripts/              # Scripts utilitarios
├── tests/                # Testes
├── .env.example          # Template de configuracao
├── .env.production       # Template para producao
├── alembic.ini           # Configuracao Alembic
├── DEPLOY.md             # Guia de primeiro deploy
└── requirements.txt      # Dependencias Python
```

## Endpoints

### Paginas Frontend

| Endpoint | Descricao |
|----------|-----------|
| `GET /` | Pagina inicial |
| `GET /empresa/{slug}` | Rotas de uma empresa |
| `GET /rota/{id}` | Detalhes de uma rota |
| `GET /busca?q=termo` | Buscar rotas |

### API (Leitura - Publica)

| Endpoint | Descricao |
|----------|-----------|
| `GET /api/empresas` | Listar empresas |
| `GET /api/empresas/{slug}` | Detalhes da empresa |
| `GET /api/empresas/{slug}/rotas` | Rotas da empresa |
| `GET /api/rotas/{id}` | Detalhes da rota |
| `GET /api/rotas/{id}/horarios` | Horarios da rota |
| `GET /api/rotas/{id}/mudancas` | Mudancas recentes |
| `GET /health` | Health check |

### API (Escrita - Requer Autenticacao)

| Endpoint | Autenticacao |
|----------|--------------|
| `POST /api/empresas` | Cookie ou `X-API-Key` |
| `PATCH /api/empresas/{slug}` | Cookie ou `X-API-Key` |
| `POST /api/rotas` | Cookie ou `X-API-Key` |
| `PATCH /api/rotas/{id}` | Cookie ou `X-API-Key` |

### Admin

Acesse `/adoado/login` para fazer login no painel administrativo.

| Endpoint | Descricao |
|----------|-----------|
| `GET /adoado/` | Dashboard |
| `POST /adoado/api/scraping/trigger` | Iniciar scraping |
| `POST /adoado/api/empresas/{id}/toggle` | Ativar/desativar empresa |
| `POST /adoado/api/rotas/{id}/toggle` | Ativar/desativar rota |
| `GET /adoado/api/logs/export` | Exportar logs (JSON/CSV) |

## Configuracao

### Variaveis de Ambiente

Copie `.env.example` para `.env` e configure:

```env
# Aplicacao
DEBUG=true                    # false em producao
APP_NAME=UseBusao

# Banco de dados
DATABASE_URL=sqlite+aiosqlite:///./usebusao.db

# CORS - Dominios permitidos
CORS_ORIGINS=["http://localhost:3000"]

# Admin - IMPORTANTE: mudar em producao!
# Gerar com: openssl rand -hex 32
ADMIN_API_KEY=change-me-in-production

# Privacidade - Salt para hash de IPs
# Gerar com: openssl rand -hex 16
IP_HASH_SALT=

# Scheduler (scraping diario as 2h)
SCHEDULER_ENABLED=true
SCRAPING_CRON_HOUR=2
```

### Producao

Para producao, use o template `.env.production` e siga o guia em [DEPLOY.md](DEPLOY.md).

## Deploy

### Branches

| Branch | Proposito |
|--------|-----------|
| `main` | Desenvolvimento |
| `prod` | Producao (deploy automatico) |

### GitHub Actions

O deploy e automatico ao fazer push na branch `prod`:

```bash
git checkout prod
git merge main
git push origin prod
```

Configure os secrets no GitHub:
- `ORACLE_HOST` - IP do servidor
- `ORACLE_USER` - Usuario SSH (ex: ubuntu)
- `ORACLE_SSH_KEY` - Chave SSH privada

### Configuracao do Servidor

Veja o guia completo em [DEPLOY.md](DEPLOY.md).

Resumo:
1. Clone o repositorio no servidor
2. Crie o venv e instale dependencias
3. Configure o `.env` com chaves seguras
4. Copie o arquivo de servico systemd:
```bash
sudo cp deploy/usebusao.service /etc/systemd/system/
sudo systemctl enable usebusao
sudo systemctl start usebusao
```

## Seguranca

O projeto implementa:

- Rate limiting (100 req/min por IP)
- Rate limiting de login (5 tentativas/15min)
- Cookies HttpOnly e Secure
- Protecao CSRF (SameSite)
- Hash de IPs com salt para privacidade
- ORM (previne SQL Injection)
- Jinja2 auto-escape (previne XSS)
- Docs desabilitados em producao
- URL admin obscura

Veja o relatorio completo em [RELATORIO_SEGURANCA.md](RELATORIO_SEGURANCA.md).

## Desenvolvimento

### Executar testes

```bash
pytest tests/ -v
```

### Gerar migration

```bash
alembic revision --autogenerate -m "Descricao da mudanca"
alembic upgrade head
```

### Disparar scraping manual

```bash
# Via curl (com autenticacao)
curl -X POST http://localhost:8000/adoado/api/scraping/trigger \
  -H "X-API-Key: sua-chave"

# Ou via script
python scripts/run_scraping.py
```

## Licenca

MIT
