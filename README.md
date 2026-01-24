# HorarioBus

Sistema de horários de ônibus mobile-first com scraping automático.

## Funcionalidades

- Consulta de horários de ônibus por empresa e rota
- Sistema de favoritos usando localStorage
- Detecção automática de mudanças nos horários
- Scraping automático semanal
- Dashboard administrativo
- API REST completa

## Requisitos

- Python 3.11+
- SQLite (desenvolvimento) ou PostgreSQL (produção)

## Instalação

1. Clone o repositório:
```bash
git clone <repo-url>
cd onibus
```

2. Crie e ative um ambiente virtual:
```bash
python -m venv venv
source venv/bin/activate  # Linux/Mac
# ou
venv\Scripts\activate  # Windows
```

3. Instale as dependências:
```bash
cd backend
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
onibus/
├── backend/
│   ├── app/
│   │   ├── main.py          # Entry point FastAPI
│   │   ├── config.py        # Configurações
│   │   ├── database.py      # Conexão com banco
│   │   ├── models/          # Modelos SQLAlchemy
│   │   ├── schemas/         # Schemas Pydantic
│   │   ├── routers/         # Endpoints da API
│   │   ├── services/        # Lógica de negócio
│   │   └── scrapers/        # Scrapers de sites
│   ├── alembic/             # Migrations
│   └── requirements.txt
└── frontend/
    ├── templates/           # Templates Jinja2
    └── static/              # CSS, JS, imagens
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

# Scheduler
SCHEDULER_ENABLED=true
SCRAPING_CRON_DAY=sun
SCRAPING_CRON_HOUR=2
```

## Adicionando Scrapers

Para adicionar suporte a uma nova empresa:

1. Crie um novo scraper em `backend/app/scrapers/`:

```python
from .base import BaseScraper

class MinhaEmpresaScraper(BaseScraper):
    async def parse_rotas(self, html: str) -> list[dict]:
        # Implementar parsing de rotas
        pass

    async def parse_horarios(self, html: str, rota_data: dict) -> list[dict]:
        # Implementar parsing de horários
        pass
```

2. Registre o scraper em `scraper_service.py`:

```python
async def _get_scraper(self, empresa: Empresa) -> BaseScraper | None:
    if empresa.slug == "minha-empresa":
        from ..scrapers.minha_empresa import MinhaEmpresaScraper
        return MinhaEmpresaScraper(empresa.id, empresa.slug, empresa.site_url)
    return None
```

## Desenvolvimento

### Executar testes

```bash
pytest
```

### Gerar migration

```bash
alembic revision --autogenerate -m "Descrição da mudança"
alembic upgrade head
```

## Deploy

### Oracle Cloud / VPS

1. Configure as variáveis de ambiente
2. Use Gunicorn com Uvicorn workers:
```bash
gunicorn app.main:app -w 4 -k uvicorn.workers.UvicornWorker
```

### Docker

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0"]
```

## Licença

MIT
