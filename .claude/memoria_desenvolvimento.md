# Memória de Desenvolvimento - UseBusao

> Documento de trabalho para servir como memoria do projeto.
> Ultima atualizacao: 2026-01-25 (implementacao de seguranca)

---

## REGRAS DE OURO

1. **SEMPRE verificar a estrutura real do projeto antes de criar arquivos ou executar comandos**
2. O venv está na RAIZ do projeto: `usebusao/.venv`
3. Requirements unificado na raiz: `requirements.txt`
4. Ativar venv com: `source .venv/bin/activate`

---

## 1. Visão Geral do Projeto

**UseBusao** é um sistema de horários de ônibus mobile-first com scraping automático. O objetivo é fornecer uma interface simples para consulta de horários de ônibus de diversas empresas, com atualizações automáticas semanais via web scraping.

### Stack Tecnológica
- **Backend**: FastAPI (Python 3.11+)
- **Banco de Dados**: SQLite (dev) / PostgreSQL (prod) via SQLAlchemy 2.0 (async)
- **Frontend**: Jinja2 Templates + Bootstrap 5 (via CDN)
- **Scraping**: httpx + BeautifulSoup4 + lxml
- **Agendamento**: APScheduler
- **Migrations**: Alembic

---

## 2. Estrutura de Arquivos (Monolito)

```
usebusao/
├── .claude/
│   ├── PRD_Sistema_Horarios_Onibus.md   # PRD original
│   ├── memoria_desenvolvimento.md        # Este arquivo
│   └── notas.md                          # Anotações rápidas
├── alembic/
│   ├── env.py                            # Configuração migrations
│   ├── script.py.mako                    # Template migrations
│   └── versions/                         # Migrations
├── app/
│   ├── __init__.py
│   ├── main.py                           # Entry point FastAPI
│   ├── config.py                         # Settings + Logging
│   ├── database.py                       # Conexão async SQLite
│   ├── constants.py                      # Constantes (enums)
│   ├── types.py                          # TypedDicts
│   ├── models/
│   │   ├── __init__.py
│   │   ├── empresa.py
│   │   ├── rota.py
│   │   ├── horario.py
│   │   ├── log_execucao.py
│   │   └── mudanca_horario.py
│   ├── schemas/
│   │   └── ...
│   ├── routers/
│   │   ├── health.py                     # GET /health, GET /ping
│   │   ├── empresas.py                   # CRUD empresas API
│   │   ├── rotas.py                      # CRUD rotas API
│   │   ├── pages.py                      # Páginas frontend
│   │   └── admin.py                      # Dashboard admin
│   ├── services/
│   │   ├── scheduler.py                  # APScheduler (diário 2h)
│   │   ├── diff.py                       # Detecção de mudanças
│   │   └── scraper_service.py            # Orquestração de scraping
│   ├── scrapers/
│   │   ├── __init__.py                   # Registry de scrapers
│   │   ├── base.py                       # BaseScraper (httpx)
│   │   ├── playwright_base.py            # PlaywrightBaseScraper
│   │   └── delrei.py                     # DelReiScraper
│   ├── static/
│   │   ├── css/
│   │   │   └── style.css
│   │   ├── js/
│   │   │   └── favoritos.js
│   │   └── img/
│   │       └── bus_custom.png
│   └── templates/
│       ├── base.html
│       ├── index.html
│       ├── empresa.html
│       ├── rota.html
│       ├── busca.html
│       ├── admin/
│       │   ├── dashboard.html
│       │   ├── logs.html
│       │   └── controles.html
│       └── errors/
│           ├── 404.html
│           └── 500.html
├── deploy/
│   └── usebusao.service                # Systemd service file
├── scripts/
│   ├── popular_banco_delrei.py
│   ├── run_scraping.py
│   └── seed_delrei.py
├── tests/
│   ├── pytest.ini
│   ├── test_constants.py
│   ├── test_types.py
│   └── scrapers/
│       └── test_delrei_scraper.py
├── .env.example
├── .gitignore
├── alembic.ini
├── README.md
└── requirements.txt                      # Único arquivo de deps
```

---

## 3. Modelos de Dados

### 3.1 Empresa
```python
id: int (PK, autoincrement)
nome: str (255, not null)
slug: str (100, unique, indexed)  # URL-friendly identifier
site_url: str | None (500)
ativa: bool (default True)
ultima_atualizacao: datetime | None
created_at: datetime
updated_at: datetime

# Relationships
rotas: list[Rota]  # cascade delete
logs: list[LogExecucao]  # cascade delete
```

### 3.2 Rota
```python
id: int (PK, autoincrement)
empresa_id: int (FK -> empresas.id, indexed)
numero: str (50, not null)  # Ex: "101", "T5"
nome: str (255, not null)   # Ex: "Centro - Terminal"
origem: str | None (255)
destino: str | None (255)
tipo: str | None (50)       # "urbano", "intermunicipal", etc.
descricao: str | None (Text)
ativa: bool (default True)
created_at: datetime
updated_at: datetime

# Relationships
empresa: Empresa
horarios: list[Horario]  # cascade delete
mudancas: list[MudancaHorario]  # cascade delete
```

### 3.3 Horario
```python
id: int (PK, autoincrement)
rota_id: int (FK -> rotas.id, indexed)
dia_semana: int (0=Segunda, 6=Domingo)
hora: time (not null)
observacao: str | None (255)
created_at: datetime
updated_at: datetime

# Relationships
rota: Rota

# Property
dia_nome: str  # "Segunda-feira", etc.
```

### 3.4 LogExecucao
```python
id: int (PK, autoincrement)
timestamp: datetime (indexed)
empresa_id: int | None (FK -> empresas.id, indexed)
status: str (50)  # "success", "error", "warning"
operacao: str (100)  # "scraping", "update", etc.
detalhes: str | None (Text)
duracao_segundos: float | None
rotas_atualizadas: int | None
horarios_atualizados: int | None

# Relationships
empresa: Empresa | None
```

### 3.5 MudancaHorario
```python
id: int (PK, autoincrement)
rota_id: int (FK -> rotas.id, indexed)
data: datetime (indexed)
tipo: str (50)  # "adicao", "remocao", "alteracao"
detalhes: str | None (Text)
dia_semana: int | None
hora_anterior: str | None (10)
hora_nova: str | None (10)

# Relationships
rota: Rota
```

---

## 4. Endpoints da API

### 4.1 Health
| Método | Endpoint | Descrição |
|--------|----------|-----------|
| GET | `/health` | Status detalhado (DB, scheduler) |
| GET | `/ping` | Keep-alive simples |

### 4.2 Empresas (prefix: `/api`)
| Metodo | Endpoint | Descricao | Auth |
|--------|----------|-----------|------|
| GET | `/empresas` | Lista empresas com contagem de rotas | - |
| GET | `/empresas/{slug}` | Detalhes de uma empresa | - |
| GET | `/empresas/{slug}/rotas` | Rotas de uma empresa | - |
| POST | `/empresas` | Criar empresa (201) | Cookie ou X-API-Key |
| PATCH | `/empresas/{slug}` | Atualizar empresa | Cookie ou X-API-Key |

### 4.3 Rotas (prefix: `/api`)
| Metodo | Endpoint | Descricao | Auth |
|--------|----------|-----------|------|
| GET | `/rotas/{id}` | Detalhes da rota com horarios | - |
| GET | `/rotas/{id}/horarios` | Horarios agrupados por dia | - |
| GET | `/rotas/{id}/mudancas` | Mudancas recentes (30 dias) | - |
| POST | `/rotas` | Criar rota (201) | Cookie ou X-API-Key |
| PATCH | `/rotas/{id}` | Atualizar rota | Cookie ou X-API-Key |

### 4.4 Admin (prefix: `/adoado`)
**Requer login via `/adoado/login`**

| Metodo | Endpoint | Descricao |
|--------|----------|-----------|
| GET | `/login` | Pagina de login |
| POST | `/login` | Processar login |
| GET | `/logout` | Logout (invalida sessao) |
| GET | `/` | Dashboard HTML |
| POST | `/api/scraping/trigger` | Disparar scraping manual |
| POST | `/api/empresas/{id}/toggle` | Ativar/desativar empresa |
| POST | `/api/rotas/{id}/toggle` | Ativar/desativar rota |
| GET | `/api/logs/export` | Exportar logs (JSON/CSV) |

### 4.5 Páginas Frontend
| Método | Endpoint | Descrição |
|--------|----------|-----------|
| GET | `/` | Home com lista de empresas |
| GET | `/empresa/{slug}` | Rotas de uma empresa |
| GET | `/rota/{id}` | Detalhes e horários |
| GET | `/busca?q=termo` | Buscar rotas |

---

## 5. Funcionalidades Implementadas

### 5.1 Backend

#### Rate Limiting
- Implementado como middleware ASGI customizado
- 100 requests por 60 segundos por IP
- Retorna 429 quando excede

#### Logging Estruturado
- JSON em produção, texto em desenvolvimento
- Campos: timestamp, level, message, module, function, line
- Contexto adicional: empresa_id, rota_id, operation
- LoggerAdapter para logs com contexto

#### Scraper Base
- Retry com backoff exponencial (1s, 5s, 15s)
- Timeout configurável (default 30s)
- User-Agent customizado
- Validação de dados antes de persistir
- Métodos abstratos: `parse_rotas()`, `parse_horarios()`

#### Scheduler
- APScheduler com AsyncIOScheduler
- Job **diário** de scraping (todo dia às 2h AM)
- Job keep-alive a cada 10 minutos
- Timezone: America/Sao_Paulo
- Configurável via `SCRAPING_CRON_DAY=*` (diário) ou `SCRAPING_CRON_DAY=sun` (semanal)

#### Diff Service
- Compara horários antigos vs novos
- Detecta: adições, remoções, alterações
- Registra em MudancaHorario
- Limpeza automática de mudanças > 30 dias

### 5.2 Frontend

#### Sistema de Favoritos
- localStorage para persistência
- Backup em cookie (30 dias)
- Restauração automática de backup
- Funções: add, remove, toggle, isFavorito
- Renderização na home page

#### Templates
- Layout responsivo com Bootstrap 5
- Breadcrumbs para navegação
- Abas para horários por dia
- Badges para mudanças recentes
- Filtro de rotas em tempo real
- Tooltips para observações

#### Admin Dashboard
- Cards com estatísticas
- Tabela de últimas execuções
- Filtros por empresa/status
- Paginação de logs
- Exportação JSON/CSV
- Botões de toggle ativo/inativo

---

## 6. Configuracoes (.env)

```env
# Aplicacao
DEBUG=false
APP_NAME=UseBusao
APP_VERSION=1.0.0

# Banco de dados
DATABASE_URL=sqlite+aiosqlite:///./usebusao.db

# API
API_PREFIX=/api
CORS_ORIGINS=["http://localhost:3000"]  # Restritivo por padrao

# Rate limiting
RATE_LIMIT_REQUESTS=100
RATE_LIMIT_WINDOW=60

# Scraping
SCRAPER_TIMEOUT=30
SCRAPER_RETRY_ATTEMPTS=3
SCRAPER_USER_AGENT=UseBusao/1.0 (+https://usebusao.app)

# Scheduler (diario as 2h)
SCHEDULER_ENABLED=true
SCRAPING_CRON_DAY=*
SCRAPING_CRON_HOUR=2
SCRAPING_CRON_MINUTE=0

# Admin - GERAR COM: openssl rand -hex 32
ADMIN_API_KEY=change-me-in-production

# Privacidade - GERAR COM: openssl rand -hex 16
IP_HASH_SALT=

# Keep-alive
KEEP_ALIVE_INTERVAL=600
```

---

## 7. Dependências (requirements.txt)

```
# FastAPI and server
fastapi>=0.109.0
uvicorn[standard]>=0.27.0

# Database
sqlalchemy>=2.0.0
alembic>=1.13.0
aiosqlite>=0.19.0

# Web scraping
beautifulsoup4>=4.12.0
httpx>=0.26.0
playwright>=1.41.0
lxml>=5.1.0

# Scheduling
apscheduler>=3.10.0

# Configuration
python-dotenv>=1.0.0
pydantic-settings>=2.1.0

# Templates
jinja2>=3.1.0

# Utilities
python-multipart>=0.0.6
```

---

## 8. Correções Feitas Durante Desenvolvimento

### 8.1 Import Error - EmpresaWithRotasCount
**Problema**: `ImportError: cannot import name 'EmpresaWithRotasCount' from 'app.schemas'`

**Solução**: Adicionado `EmpresaWithRotasCount` ao `__init__.py` de schemas:
```python
from .empresa import EmpresaBase, EmpresaCreate, EmpresaResponse, EmpresaUpdate, EmpresaWithRotasCount
```

### 8.2 pydantic-settings
**Problema**: `pydantic_settings` não estava no requirements.txt

**Solução**: Adicionado `pydantic-settings>=2.1.0` ao requirements.txt

---

### Sessao 7 - 2026-01-26 (DKN Transporte e Refinamento UX)

**Objetivo**: Integração da Viação DKN Transporte e melhorias significativas de experiência do usuário.

- **DKN Transporte**:
  - Criado scraper `DKNScraper` (`dkn.py`) herdando de `PlaywrightBaseScraper`.
  - Diferente da Del Rei, a DKN é municipal e tem PDFs hospedados em Supabase/Google Cloud.
  - Parsing de PDF reutilizado da Del Rei (mesmo padrão de colunas), mas com ajustes para layouts específicos.
  - Script `popular_banco_dkn.py` (ou integrado na rotina) para popular dados.
  - Limpeza de tags "INTERMUNICIPAL" incorretas.

- **Refinamento UX/UI**:
  - **"Ver todas as rotas"**: Adicionado botão na Home e nova página `/rotas` listando todas as linhas ordenadas.
  - **Observações Inteligentes**:
    - Implementado `collapse` ("Ler mais") para observações longas que quebravam o layout.
    - **Blacklist**: Filtro para remover textos boilerplate inúteis ("Para saber mais...", "Acesse o link...") do scraper.
    - Correção de espaçamento e quebra de palavras.
  - **Favoritos**: Ajuste no layout para o nome da direção ocupar todo espaço disponível (`flex-grow`), evitando truncamento prematuro.
  - **Rodapé**: Correção de espaçamento (margem extra removida).

- **Arquivos**:
  - `app/scrapers/dkn.py`
  - `app/templates/todas_rotas.html`
  - `scripts/verify_observacoes.py`
  - `scripts/verify_observacoes.py`
  - Updates em `base.html`, `index.html`, `rota.html`.

---

### Sessao 8 - 2026-01-26 (Sistema de Rotas Relacionadas)

**Objetivo**: Implementar sistema de recomendação de "Rotas Sugeridas" no final da página de detalhes da rota, para aumentar o engajamento e facilitar a navegação.

- **Backend**:
  - Lógica implementada em `app/routers/pages.py`.
  - Busca rotas que compartilham **Origem** OU **Destino** com a rota atual.
  - Query randomizada (`order_by(func.random())`) limitando a 6 sugestões.
  - Exclui a própria rota da lista.

- **Frontend**:
  - Criado componente de **Carousel Horizontal** em `rota.html`.
  - CSS adicionado em `style.css` para permitir scroll horizontal suave (`overflow-x: auto`) em mobile e desktop.
  - Cards das rotas sugeridas seguem o padrão visual "Neobrutalista" do site.
  - Exibição condicional: seção só aparece se houver rotas relacionadas.

- **Arquivos Impactados**:
  - `app/routers/pages.py`
  - `app/templates/rota.html`
  - `app/static/css/style.css`

---

## 9. Proximos Passos (Pendente)

### 9.1 Scraper Del Rei & DKN
- [x] Rodar scraping inicial para popular banco de dados
- [x] Tratar linhas operadas pela DKN Transporte
- [ ] Monitorar estabilidade dos scrapers (pdfs quebrados)

### 9.2 Seguranca
- [x] Proteger APIs de escrita com autenticacao
- [x] Cookie com flag `secure` em producao
- [x] Invalidar sessao no logout
- [x] CORS restritivo por padrao
- [x] Warning para senha padrao
- [x] Docs escondidos em producao
- [x] Rate limit com cleanup
- [x] Hash de IP com salt

### 9.3 Deploy
- [ ] ~~CI/CD com GitHub Actions~~ (removido - deploy manual)
- [x] Branch `prod` para deploy
- [x] Arquivo systemd para Oracle Cloud
- [x] Guia de deploy (DEPLOY.md)
- [ ] Configurar servidor Oracle Cloud
- [ ] Configurar dominio e HTTPS

### 9.4 Para Implementar (Fase 4)
- [ ] Testes unitarios (pytest)
- [ ] Testes de integracao
- [ ] Testes e2e (Playwright)
- [ ] Cache de respostas
- [ ] PWA (manifest.json, service worker)
- [ ] SEO (meta tags, sitemap.xml, robots.txt)
- [ ] Google AdSense

---

## 12. Empresas Cadastradas

### 12.1 Viação Del Rei
- **Slug**: `viacao-del-rei`
- **Site**: https://viacaodelrei.com.br/linhas/
- **Scraper**: `DelReiScraper`
- **Tipo**: Predominantemente Intermunicipal
- **Status**: Ativo

### 12.2 DKN Transporte
- **Slug**: `dkn-transporte` (ou similar)
- **Site**: https://dkntransporte.com.br/horarios
- **Scraper**: `DKNScraper`
- **Tipo**: Municipal (São João del-Rei)
- **Status**: Ativo
- **Obs**: Scraper compartilha lógica de PDF com Del Rei.

---

## 13. Histórico de Sessões
(Mantido histórico anterior...)


```bash
# Ativar ambiente virtual
source .venv/bin/activate

# Iniciar servidor de desenvolvimento
uvicorn app.main:app --reload

# Executar testes
pytest tests/ -v

# Criar migration
alembic revision --autogenerate -m "Descricao"

# Aplicar migrations
alembic upgrade head

# Reverter ultima migration
alembic downgrade -1

# Acessar admin (navegador)
# Va para: http://localhost:8000/adoado/login

# Disparar scraping manual (via API com X-API-Key)
curl -X POST http://localhost:8000/adoado/api/scraping/trigger \
  -H "X-API-Key: change-me-in-production"

# Criar empresa (requer autenticacao)
curl -X POST http://localhost:8000/api/empresas \
  -H "Content-Type: application/json" \
  -H "X-API-Key: change-me-in-production" \
  -d '{"nome":"Empresa","slug":"empresa"}'

# Deploy para producao
git checkout prod
git merge main
git push origin prod  # Dispara deploy automatico

# Gerar chaves seguras para producao
openssl rand -hex 32  # ADMIN_API_KEY
openssl rand -hex 16  # IP_HASH_SALT
```

---

## 11. Notas Técnicas

### 11.1 Async/Await
Todo o backend usa async/await:
- `AsyncSession` para SQLAlchemy
- `httpx.AsyncClient` para requests HTTP
- `AsyncIOScheduler` para APScheduler

### 11.2 Rate Limiter
Implementado como middleware ASGI (não Starlette middleware) para funcionar corretamente com FastAPI. Usa dicionário em memória - em produção considerar Redis.

### 11.3 Templates
Os templates Jinja2 ficam em `app/templates/` e são servidos pelo FastAPI. O path é resolvido relativamente ao `main.py`.

### 11.4 Static Files
Servidos via `StaticFiles` do FastAPI montado em `/static`. CSS, JS e imagens ficam em `app/static/`.

### 11.5 Scrapers com Playwright
Para sites que usam JavaScript para renderizar conteúdo (como WordPress + Elementor), usamos Playwright em vez de httpx + BeautifulSoup simples.

**Estrutura**:
- `scrapers/playwright_base.py` - Base class com Playwright
- `scrapers/delrei.py` - Scraper específico para Viação Del Rei
- `scrapers/__init__.py` - Registry de scrapers por slug

**Registry**:
```python
SCRAPER_REGISTRY = {
    "viacao-del-rei": DelReiScraper,
    "del-rei": DelReiScraper,
    "delrei": DelReiScraper,
}
```

---

## 12. Empresas Cadastradas

### 12.1 Viação Del Rei
- **Slug**: `viacao-del-rei`
- **Site**: https://viacaodelrei.com.br/linhas/
- **Tecnologia**: WordPress + Elementor (JavaScript dinâmico)
- **Scraper**: `DelReiScraper` (Playwright + pdfplumber)
- **Tipo de rotas**: Intermunicipal
- **Total de linhas**: 31 (algumas operadas pela DKN Transporte)

**Estrutura do site**:
- Rotas listadas em "flip boxes" do Elementor
- Cada flip box tem título "LINHA: XXX" e link para PDF
- PDFs em: `https://viacaodelrei.com.br/linha/XXX.pdf`

**Estrutura dos PDFs** (detecção dinâmica de colunas):
- O scraper detecta automaticamente as colunas baseado nos cabeçalhos (SEGUNDA, SÁBADO, DOMINGO)
- Suporta layouts variados entre diferentes PDFs
- Detecta pares de cabeçalhos para separar lado esquerdo/direito
- Cada lado tem 3 colunas: Seg-Sex, Sábado, Dom/Feriado

**Status das rotas**:
- 16 rotas com extração bem sucedida (2127 horários)
- 7 rotas sem horários (5 PDFs 404, 2 comunicados)
- 8 rotas operadas por DKN (não processadas)
- Taxa de sucesso: 69.6%

**Para testar o scraper**:
```bash
cd backend
source ../.venv/bin/activate
python seed_delrei.py        # Cadastra empresa no banco
python test_delrei_scraper.py # Testa o scraper
```

**Dependências extras**: `pdfplumber`, `pymupdf`

---

## 13. Histórico de Sessões

### Sessão 3 - 2026-01-24 (Debug do Scraper)
- Análise linha por linha dos dados extraídos
- Identificados problemas na detecção de colunas por posição X fixa
- Implementada detecção dinâmica de colunas baseada nos cabeçalhos do PDF
- Correções feitas:
  1. Detecção automática de SEGUNDA, SÁBADO, DOMINGO nos PDFs
  2. Separação correta de lados quando cabeçalhos estão perto do centro
  3. Tratamento de variações como "SEXTA-FEIRA" e "SEGUNDA, QUARTA E SEXTA"
  4. Remoção de FERIADO como coluna separada (faz parte de DOMINGO E FERIADO)
- **Resultado final**: 16 rotas, 2127 horários, taxa de sucesso 69.6%
- PDFs problemáticos identificados:
  - 102, 111: Comunicados de alteração (linhas descontinuadas)
  - 112, 113, 114, 117, 127: PDFs inexistentes (erro 404)

### Sessão 2 - 2026-01-24 (Scraper Del Rei)
- Implementado `PlaywrightBaseScraper` para sites com JavaScript
- Criado `DelReiScraper` para Viação Del Rei
- Configurado registry de scrapers em `scrapers/__init__.py`
- Scripts de teste: `seed_delrei.py`, `test_delrei_scraper.py`
- Descoberto que horários estão em PDFs (não HTML)
- Implementado parsing de PDF com `pdfplumber` e detecção por posição X
- **Resultado inicial**: 31 rotas encontradas

### Sessão 1 - 2026-01-23
- Implementação completa das Fases 1, 2 e 3 do plano
- Criados 48 arquivos
- Backend funcional com API REST
- Frontend com Bootstrap 5
- Admin dashboard
- Sistema de favoritos
- Scheduler configurado
- Diff service para mudanças

**Bugs corrigidos**:
1. Import de EmpresaWithRotasCount
2. Dependência pydantic-settings


### Sessão 4 - 2026-01-24 (Refatoração Frontend - Neobrutalismo)
- **Tema Visual**:
  - Adoção da estética **Neobrutalista ("Brite")**: Alto contraste, bordas grossas (`2-3px solid #000`), sombras projeatadas duras (`box-shadow: 4px 4px 0px #000`).
  - Cores: Amarelo (`#ffc107`) para ações, Roxo (`bg-brutal-main`) para Navbar, Branco (`#ffffff`) para cards.
  - Tipografia: Fonte **Inter** (Google Fonts).

- **Identidade Visual**:
  - Implementação de logo personalizado (PNG) fornecido pelo usuário (`bus_custom.png`).
  - Remoção de sombra ("flat look") especificamente no ícone do banner principal.

- **Frontend (UX/UI)**:
  - **Navbar**: Removido link redundante "Início".
  - **Hero Section**: Layout centralizado com busca proeminente.
  - **Cards**: Estilização consistente para rotas e empresas com efeitos de hover e badges de alto contraste.
  - **Badges**: Criação de `badge-intermunicipal` (fundo escuro, texto branco) para corrigir problemas de legibilidade.
  - **Rodapé**: Simplificado, texto 100% branco, link de créditos atualizado.

- **Melhorias Funcionais**:
  - **Favoritos**: Botão de ação (Favoritar/Remover) reestilizado para estados explícitos (Amarelo/Estrela para adicionar, Vermelho/Lixeira para remover). Correção de inconsistência visual na Home.
  - **Tratamento de Erros**: Exibição tratada para rotas deletadas na seção "Mudanças Recentes".

- **Arquivos Impactados**:
  - Templates: `base.html`, `index.html`, `rota.html`.
  - CSS: `frontend/static/css/style.css` (criação de utilitários `.brutal-box`, `.brutal-shadow`, `.brutal-border`).
  - JS: `favoritos.js` (lógica de estilo do botão).


### Sessao 5 - 2026-01-25 (Reestruturacao para Monolito)

**Objetivo**: Organizar projeto para deploy na Oracle Cloud (monolito).

- **Reestruturacao Completa**:
  - Eliminadas pastas separadas `backend/` e `frontend/`
  - Codigo movido para raiz: `app/`, `alembic/`, `tests/`, `scripts/`
  - Templates e static files movidos para `app/templates/` e `app/static/`
  - Unico `requirements.txt` na raiz (unificou prod + dev)
  - Removido venv duplicado (havia um na raiz e outro em backend/)

- **Scheduler Atualizado**:
  - Alterado de **semanal** (domingo 2h) para **diario** (todo dia 2h)
  - Configuracao via `SCRAPING_CRON_DAY=*`

- **Deploy Configurado**:
  - `.github/workflows/deploy.yml` - CI/CD via GitHub Actions + SSH
  - `deploy/usebusao.service` - Arquivo systemd para Oracle Cloud
  - Sem Docker (muito pesado para Always Free tier)


### Sessao 6 - 2026-01-25 (Implementacao de Seguranca)

**Objetivo**: Implementar todas as correcoes de seguranca identificadas no relatorio.

- **Branch de Producao**:
  - Criada branch `prod` separada para deploy
  - GitHub Actions agora faz deploy apenas da branch `prod`
  - Branch `main` para desenvolvimento

- **Autenticacao de API**:
  - Criada dependencia `require_api_auth` em `app/routers/admin.py`
  - Aceita autenticacao via cookie de sessao OU header `X-API-Key`
  - Endpoints protegidos: `POST /api/empresas`, `PATCH /api/empresas/{slug}`, `POST /api/rotas`, `PATCH /api/rotas/{id}`

- **Seguranca de Cookie**:
  - Adicionada flag `secure=not settings.debug` no cookie de login
  - Em producao, cookie so e enviado via HTTPS
  - Logout agora invalida sessao no servidor (deleta token de `_admin_sessions`)

- **Configuracoes de Producao**:
  - CORS default alterado de `["*"]` para `["http://localhost:3000"]`
  - Adicionado `ip_hash_salt` para hash de IPs com salt
  - Docs (`/docs`, `/redoc`, `/openapi.json`) desabilitados quando `DEBUG=false`
  - Warning no log se usar `admin_api_key` padrao

- **Rate Limit**:
  - Adicionado cleanup periodico de IPs inativos (a cada 5 minutos)
  - Previne memory leak em producao

- **Arquivos Criados/Modificados**:
  - `.env.production` - Template para producao
  - `.env.example` - Atualizado com `IP_HASH_SALT`
  - `DEPLOY.md` - Guia completo de primeiro deploy
  - `README.md` - Atualizado com info de seguranca
  - `deploy/usebusao.service` - Corrigido path (removido `backend/`)
  - `app/config.py` - Adicionado `ip_hash_salt`
  - `app/main.py` - Docs condicionais, warning, rate limit cleanup
  - `app/routers/admin.py` - `require_api_auth`, cookie secure, logout fix
  - `app/routers/empresas.py` - Auth em POST/PATCH
  - `app/routers/rotas.py` - Auth em POST/PATCH
  - `app/services/estatisticas.py` - Hash IP com salt

- **Checklist de Seguranca Implementado**:
  - [x] API de escrita protegida
  - [x] Cookie com flag `secure`
  - [x] Sessao invalidada no logout
  - [x] CORS restritivo por padrao
  - [x] Warning para senha padrao
  - [x] Docs escondidos em producao
  - [x] Rate limit com cleanup
  - [x] Hash de IP com salt

**Commit**: `f6be1ff` - "Implementar correcoes de seguranca para producao"


### Sessao 5 (continuacao) - Estrutura Final

```
usebusao/
├── .claude/
├── alembic/
├── app/
│   ├── static/
│   ├── templates/
│   └── ...
├── deploy/
├── scripts/
├── tests/
├── .env.example
├── .env.production
├── .gitignore
├── alembic.ini
├── DEPLOY.md
├── README.md
├── RELATORIO_SEGURANCA.md
└── requirements.txt
```
