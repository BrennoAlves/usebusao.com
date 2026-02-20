# usebusao.com — Contexto para Agentes

> Leia este arquivo inteiro antes de alterar qualquer coisa no projeto.
> Toda documentação e comentários devem ser escritos em **português brasileiro**.

---

## O que é o usebusao.com

Sistema web de consulta de horários de ônibus com scraping automático. Atende a região de São João del-Rei (MG), cobrindo 3 empresas: Viação Del Rei, DKN Transporte e Viação Edilson.

**URL de produção:** https://usebusao.com  
**Admin:** https://usebusao.com/adoado (protegido por `ADMIN_API_KEY`)

---

## Stack Tecnológica

| Camada | Tecnologia | Notas |
|---|---|---|
| Backend | **FastAPI** (Python 3.14+) | Async, uvicorn |
| Banco | **SQLite** (dev e produção atual) / **PostgreSQL** (suportado) | SQLAlchemy 2.0 async |
| Migrations | **Alembic** | `alembic/` na raiz |
| Frontend | **Jinja2** + **Bootstrap 5** | Templates server-side |
| Design | **Neobrutalism** | Bordas grossas, sombras sólidas, cores vibrantes |
| Scraping | **Playwright** + **pdfplumber** / **PyMuPDF** | Headless Chromium |
| AI | **Google Gemini** (`gemini-2.0-flash`) | Editor de horários via chat |
| Scheduler | **APScheduler** (async) | Scraping diário automático |
| Testes | **Pytest** + **pytest-asyncio** | suíte unit + integration + smoke + e2e_admin + live_scraper |
| Config | **Pydantic Settings** + `.env` | `app/config.py` |

---

## Estrutura do Projeto

```
horariobus/
├── app/
│   ├── config.py              # Settings via Pydantic (variáveis de ambiente)
│   ├── constants.py           # Enums: DiaSemana, LogStatus, MudancaTipo
│   ├── custom_types.py        # TypedDicts: RotaScrapedData, HorarioScrapedData
│   ├── database.py            # Engine async, sessões, init/shutdown
│   ├── main.py                # Entry point FastAPI, middlewares, lifespan
│   │
│   ├── models/                # SQLAlchemy 2.0 (Mapped)
│   │   ├── empresa.py         # Empresa de ônibus
│   │   ├── rota.py            # Rota (pertence a Empresa)
│   │   ├── horario.py         # Horário (pertence a Rota, dia_semana + hora)
│   │   ├── acesso.py          # Registro de acesso (analytics)
│   │   ├── log_execucao.py    # Log de scraping
│   │   ├── mudanca_horario.py # Histórico de mudanças
│   │   ├── problema_rota.py   # Problemas reportados por usuários
│   │   └── system.py          # SyncLog (auditoria)
│   │
│   ├── routers/
│   │   ├── pages.py           # Páginas públicas (home, empresa, rota)
│   │   ├── empresas.py        # API REST /api/empresas
│   │   ├── rotas.py           # API REST /api/rotas
│   │   ├── health.py          # /health, /ping
│   │   └── admin/             # Painel admin (pacote)
│   │       ├── __init__.py    # Monta router principal
│   │       ├── dependencias.py # Auth, sessões, rate limiting, templates
│   │       ├── auth.py        # Login/Logout
│   │       ├── dashboard.py   # Dashboard + Problemas
│   │       ├── acoes.py       # Toggle empresa/rota, scraping, logs
│   │       └── horarios.py    # Editor de horários, XLSX, Gemini
│   │
│   ├── schemas/               # Pydantic (request/response validation)
│   ├── scrapers/              # Web scrapers
│   │   ├── base.py            # BaseScraper (ABC) — HTTP fetch, retry, parse
│   │   ├── playwright_base.py # PlaywrightBaseScraper (ABC) — browser automation
│   │   ├── delrei.py          # DelReiScraper (PDF parsing via pdfplumber)
│   │   ├── dkn.py             # DKNScraper (Playwright)
│   │   ├── edilson.py         # EdilsonScraper (Playwright)
│   │   ├── pdf_utils.py       # Utilitários compartilhados de PDF
│   │   └── constants.py       # Constantes de scraping
│   │
│   ├── services/
│   │   ├── diff.py            # Compara horários novos vs banco
│   │   ├── estatisticas.py    # Analytics (acessos, visitantes, populares)
│   │   ├── excel_service.py   # Import/Export XLSX
│   │   ├── gemini_service.py  # Integração com Google Gemini
│   │   ├── scheduler.py       # APScheduler para scraping automático
│   │   ├── scraper_service.py # Orquestrador de scraping
│   │   └── update_manager.py  # Fluxo scraping → diff → banco
│   │
│   ├── utils/cache.py         # TTL cache in-memory para funções async
│   ├── static/                # CSS, JS, imagens, manifest.json, sw.js
│   └── templates/             # Jinja2 (base.html, admin/base_admin.html)
│
├── scripts/
│   ├── seeding/               # Carga inicial de empresas no banco
│   ├── manual_scrapers/       # Scraping individual por empresa
│   ├── ops/                   # safe_pull_deploy.py, deploy.py (legado), run_scraping.py, usebusao.service
│   ├── maintenance/           # cleanup_routes, clear_changes, reprocess_observations
│   └── verification/          # Validação de dados (verify_routes, dump_dkn, etc)
│
├── tests/
│   ├── unit/                  # Testes unitários (scrapers, types, constants)
│   └── integration/           # Smoke tests de API
│
├── alembic/                   # Migrations do banco
├── .claude/                   # Esta documentação
├── requirements.txt
├── .env.example               # Template de configuração
└── README.md
```

---

## Banco de Dados — Modelo de Dados

```
Empresa (1) ──→ (N) Rota (1) ──→ (N) Horario
                         │──→ (N) MudancaHorario
                         │──→ (N) Acesso
                         └──→ (N) ProblemaRota
Empresa (1) ──→ (N) LogExecucao
SyncLog (independente)
```

**Campos chave de `Rota`:** `numero`, `nome`, `slug`, `origem`, `destino`, `ativa`, `observacoes`, `saida_label_ida`, `saida_label_volta`, `review_status`, `last_reviewed_at`

**Campos chave de `Horario`:** `rota_id`, `dia_semana` (0=seg, 6=dom), `hora` (Time), `observacao`, `nota`

---

## Design System — Neobrutalism

O site usa estilo **Neobrutalist** com estas características visuais:

### Fontes
- **Display:** Space Grotesk (títulos, headers)
- **Body:** Inter (texto, UI)
- Carregadas via Google Fonts

### Paleta
| Token | Cor | Uso |
|---|---|---|
| `--brutal-pink` | `#FF6B9D` | Destaques, CTAs |
| `--brutal-yellow` | `#FFE156` | Badges, alertas |
| `--brutal-purple` | `#9B5DE5` | Sidebar admin, marca |
| `--brutal-cyan` | `#4ECDC4` | Sucesso, confirmações |
| `--brutal-black` | `#1A1A1A` | Bordas, texto |
| `--brutal-white` | `#FAFAFA` | Backgrounds |
| `--brutal-cream` | `#FFF8E7` | Background alternativo |

### Elementos Visuais
- **Bordas:** `3px solid var(--brutal-black)` em tudo
- **Sombras:** `5px 5px 0px var(--brutal-black)` (sólidas, sem blur)
- **Border radius:** `8px`
- **Botões:** `.btn-brutal`, `.btn-brutal-outline` (com hover que move a sombra)
- **Cards:** `.content-card` (fundo + borda + sombra sólida)
- **Tabelas:** `.table-brutal` (headers coloridos, bordas grossas)
- **Background:** Pattern de dots com `radial-gradient`

### Regras ao criar UI
1. **Nunca** usar bordas finas (1px) — mínimo `var(--border-width)` (3px)
2. **Nunca** usar sombras com blur — sempre sólidas
3. **Nunca** usar cores genéricas (red, blue) — usar a paleta definida
4. **Sempre** usar as fontes do design system
5. Templates públicos extendem `base.html`, admin extende `base_admin.html`

---

## Autenticação Admin

O admin usa autenticação simples por cookie:
- Login com `ADMIN_API_KEY` (definida no `.env`)
- Sessão armazenada em memória (dict `_admin_sessions`)
- Cookie `admin_token` com sessão UUID
- Rate limiting de login por IP (5 tentativas / 15min)
- **Prefixo das rotas admin:** `/adoado`

**Dependências reutilizáveis** em `admin/dependencias.py`:
- `require_api_auth()` — dependency para proteger endpoints de API
- `get_admin_session()` — verifica sessão via cookie
- `verify_session()` / `create_session()` / `invalidate_session()`

---

## Scrapers — Como Funcionam

Cada empresa tem um scraper que herda de `PlaywrightBaseScraper`:

| Scraper | Método de extração | Particularidade |
|---|---|---|
| `DelReiScraper` | PDF parsing (pdfplumber) | Extrai tabelas de PDF com detecção de colunas por coordenadas |
| `DKNScraper` | HTML scraping (Playwright) | Navegação em site com JavaScript |
| `EdilsonScraper` | HTML scraping (Playwright) | Separa variantes de rota (Mococa, Iago, Direto) |

**Fluxo automático:**
1. `SchedulerService` dispara diariamente (configurável via cron)
2. `ScraperService.scrape_all_empresas()` executa cada scraper
3. `UpdateManager` coordena: scraping → `DiffService` (compara) → salva mudanças
4. `LogExecucao` registra resultado de cada execução

---

## Scripts — Quando e Como Usar

Todos executados da raiz com `.venv/bin/python -m scripts.<pasta>.<script>`.

| Script | Quando usar |
|---|---|
| `seeding/seed_*` | Primeiro setup ou pós-reset do banco |
| `manual_scrapers/run_*` | Popular banco do zero para uma empresa |
| `ops/run_scraping` | Testar fluxo automático de scraping |
| `ops/safe_pull_deploy.py` | Deploy seguro: pull + migrate + restart + smoke + rollback automático |
| `ops/deploy.py` | Fluxo legado automatizado (usa safe_pull_deploy no servidor) |
| `maintenance/cleanup_routes` | Após scraping criar rotas sem horários |
| `maintenance/clear_changes` | Resetar alertas de "horário alterado" |
| `maintenance/reprocess_observations` | Limpar observações com HTML/lixo |
| `verification/verify_routes` | Comparar banco vs site em tempo real |

> Referência detalhada de todos os comandos: `.claude/comandos.md`

---

## Testes — Gate de Qualidade

```bash
.venv/bin/pytest tests/unit tests/integration -m "not live_scraper" -x -q
```

- Testes com marcadores: `integration`, `smoke`, `e2e_admin`, `live_scraper`
- **OBRIGATÓRIO:** Rodar a suíte de testes antes de finalizar qualquer feature ou correção que altere lógica de negócio, scrapers, models, routers, services ou scripts. Se os testes falharem, corrija antes de considerar a tarefa concluída.
- Alterações puramente visuais (templates, CSS, textos estáticos) não exigem testes.

---

## Regras de Desenvolvimento

1. **Português brasileiro** em toda documentação, docstrings e comentários
2. **Não adicionar dependências** sem descrever impactos/benefícios e pedir aprovação
3. **Não fazer commit** A menos que solicitado pelo usuário
4. **Rodar testes** antes de qualquer deploy
5. **Manter docstrings** em todos os módulos Python
6. **Seguir o design system** Neobrutalist ao alterar UI
7. **Usar SQLAlchemy 2.0** com Mapped types (não usar style antigo)
8. **Usar async** em toda interação com banco (AsyncSession)
9. **Imports relativos** dentro do pacote `app/` (ex: `from ..models import Rota`)
10. **Migrations Alembic** obrigatórias ao alterar models

---

## Variáveis de Ambiente

As mais importantes (ver `.env.example` para todas):

| Variável | Obrigatória | Descrição |
|---|---|---|
| `DATABASE_URL` | Sim | Conexão do banco |
| `ADMIN_API_KEY` | Sim | Senha do painel admin |
| `GEMINI_API_KEY` | Não | Para edição de horários via AI |
| `SCHEDULER_ENABLED` | Não | Habilita scraping automático (default: true) |
| `DEBUG` | Não | Habilita docs da API em /docs (default: false) |

> **Ambiente de produção atual (confirmado em 13/02/2026):**
> `DATABASE_URL=sqlite+aiosqlite:///./usebusao.db`
> Portanto, rotinas de backup/deploy devem considerar SQLite (não `pg_dump`).
