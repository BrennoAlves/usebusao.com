# usebusao.com

> **Sistema de horários de ônibus com scraping automático.**

O UseBusão é uma plataforma mobile-first para consulta de horários de transporte público na região de São João del-Rei (MG). Cobre 4 viações: Del Rei, DKN, Edilson e Presidente. Scraping diário mantém os horários sempre atualizados e detecta alterações automaticamente.

---

## Funcionalidades

**Para o usuário**
- Busca por número ou nome de linha
- Interface mobile-first (Bootstrap 5 + Neobrutalism)
- Horários agrupados por tipo de dia (útil, sábado, domingo)
- Favoritos offline via LocalStorage
- Alertas de mudança de horário

**Backend / Admin**
- Scraping automático (Playwright para HTML, pdfplumber/PyMuPDF para PDF)
- Painel admin em `/adoado`: logs, editor de horários, controle de rotas, eventos especiais, revisão de mudanças
- Cache em memória com TTL · banco async (SQLAlchemy 2.0) · migrations via Alembic

---

## Stack

Python 3.11+ · FastAPI · SQLite (prod) / PostgreSQL (suportado) · Jinja2 · APScheduler · Playwright · uv

---

## Como rodar localmente

**Pré-requisitos:** Python 3.11+, [uv](https://docs.astral.sh/uv/), Git.

```bash
git clone https://github.com/seu-usuario/usebusao.git
cd usebusao

uv sync                              # cria .venv e instala deps
uv run pre-commit install            # guardrails de código
uv run playwright install chromium   # necessário para scraper Edilson

cp .env.example .env                 # ajustar ADMIN_API_KEY

uv run alembic upgrade head          # cria o banco SQLite

# Popular com dados iniciais (opcional)
uv run python -m scripts.seeding.seed_delrei
uv run python -m scripts.ops.run_scraping

uv run uvicorn app.main:app --reload
# http://localhost:8000  |  admin: http://localhost:8000/adoado
```

---

## Testes

```bash
# Gate de deploy (obrigatório antes de qualquer push)
uv run pytest tests/unit tests/integration -m "not live_scraper" -x -q

# Suíte completa
uv run pytest tests/ -v
```

Marcadores: `integration` · `smoke` · `e2e_admin` · `live_scraper` (requer rede externa, não bloqueia CI).

---

## Deploy

O projeto roda em `/app/usebusao/` via systemd (`usebusao.service`).

```bash
# No servidor (SSH)
cd /app/usebusao
.venv/bin/python -m scripts.ops.safe_pull_deploy
```

O script faz: backup SQLite → `git pull` → `alembic upgrade head` → restart → smoke checks → rollback automático em falha.

---

## Estrutura

```
usebusao/
├── app/
│   ├── main.py          # entry point (registra routers, lifespan)
│   ├── config.py        # Settings via pydantic-settings
│   ├── middleware.py    # middlewares (rate limit, segurança, cache, redirects)
│   ├── errors.py        # handlers 401/404/500
│   ├── models/          # SQLAlchemy 2.0
│   ├── schemas/         # Pydantic
│   ├── routers/         # pages, empresas, rotas, health, seo, admin/
│   ├── services/        # lógica de negócio
│   ├── scrapers/        # DelRei, DKN, Edilson, Presidente
│   ├── templates/       # Jinja2
│   └── static/          # CSS, JS, imagens
├── scripts/             # seeding, scraping manual, deploy, manutenção
├── tests/               # unit/ + integration/
├── alembic/             # migrations
├── AGENTS.md            # contexto completo para agentes de IA
└── pyproject.toml
```

---

## Segurança

- Rate limiting por IP (in-memory)
- IPs armazenados como hash com salt (LGPD)
- Auth admin: cookie + remember-me HMAC stateless (30 dias)
- Anti-spam no formulário: honeypot + timestamp assinado + desafio JS + checkbox + rate limit — sem CAPTCHA
- Secrets nunca no código: apenas em `.env` (gitignored)
- Guardrails automáticos: ruff, bandit, gitleaks no pre-commit
