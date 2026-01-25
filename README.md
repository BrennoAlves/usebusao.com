# HorarioBus

Sistema de horários de ônibus mobile-first com scraping automático.

## Funcionalidades

- Consulta de horários de ônibus por empresa e rota
- Sistema de favoritos usando localStorage
- Detecção automática de mudanças nos horários
- Scraping automático diário (2h da madrugada)
- Dashboard administrativo
- API REST completa

## Requisitos

- Python 3.11+
- SQLite (desenvolvimento) ou PostgreSQL (produção)

## Instalação

1. Clone o repositório:
```bash
git clone <repo-url>
cd horariobus
```

2. Crie e ative um ambiente virtual:
```bash
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# ou
.venv\Scripts\activate  # Windows
```

3. Instale as dependências:
```bash
pip install -r requirements.txt
```

4. Crie o arquivo `.env` (opcional):
```bash
cp .env.example .env
# Edite o arquivo com suas configurações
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
horariobus/
├── .claude/              # Documentação do projeto
├── .github/workflows/    # CI/CD (GitHub Actions)
├── alembic/              # Migrations do banco
├── app/
│   ├── models/           # Modelos SQLAlchemy
│   ├── routers/          # Endpoints da API
│   ├── schemas/          # Schemas Pydantic
│   ├── scrapers/         # Scrapers de sites
│   ├── services/         # Lógica de negócio
│   ├── static/           # CSS, JS, imagens
│   ├── templates/        # Templates Jinja2
│   ├── main.py           # Entry point FastAPI
│   ├── config.py         # Configurações
│   └── database.py       # Conexão com banco
├── deploy/               # Arquivos de deploy
├── scripts/              # Scripts utilitários
├── tests/                # Testes
├── .env.example          # Template de configuração
├── alembic.ini           # Configuração Alembic
└── requirements.txt      # Dependências Python
```

## Uso

### Endpoints Principais

- `GET /` - Página inicial
- `GET /empresa/{slug}` - Rotas de uma empresa
- `GET /rota/{id}` - Detalhes de uma rota
- `GET /busca?q=termo` - Buscar rotas

### API

- `GET /api/empresas` - Listar empresas
- `GET /api/empresas/{slug}` - Detalhes da empresa
- `GET /api/rotas/{id}` - Detalhes da rota
- `GET /api/rotas/{id}/horarios` - Horários da rota
- `GET /api/rotas/{id}/mudancas` - Mudanças recentes
- `GET /health` - Health check

### Admin

Acesse `/admin` com o header `X-API-Key` configurado.

Endpoints administrativos:
- `GET /admin/` - Dashboard
- `GET /admin/logs` - Logs de execução
- `GET /admin/controles` - Controles de scraping
- `POST /admin/api/scraping/trigger` - Iniciar scraping manual

## Configuração

Variáveis de ambiente (`.env`):

```env
# Aplicação
DEBUG=false
APP_NAME=HorarioBus

# Banco de dados
DATABASE_URL=sqlite+aiosqlite:///./horariobus.db

# Admin
ADMIN_API_KEY=sua-chave-secreta

# Scheduler (scraping diário às 2h)
SCHEDULER_ENABLED=true
SCRAPING_CRON_DAY=*
SCRAPING_CRON_HOUR=2
```

## Deploy (Oracle Cloud)

### Via GitHub Actions

O deploy é automático ao fazer push na branch `main`. Configure os secrets no GitHub:

- `ORACLE_HOST` - IP do servidor
- `ORACLE_USER` - Usuário SSH (ex: ubuntu)
- `ORACLE_SSH_KEY` - Chave SSH privada

### Configuração do Servidor

1. Clone o repositório no servidor
2. Crie o venv e instale dependências
3. Copie o arquivo de serviço:
```bash
sudo cp deploy/horariobus.service /etc/systemd/system/
sudo systemctl enable horariobus
sudo systemctl start horariobus
```

## Desenvolvimento

### Executar testes

```bash
pytest tests/ -v
```

### Gerar migration

```bash
alembic revision --autogenerate -m "Descrição da mudança"
alembic upgrade head
```

## Licença

MIT
