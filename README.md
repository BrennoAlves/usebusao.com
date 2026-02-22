# 🚌 usebusao.com

> **Sistema inteligente de horários de ônibus com atualizações automáticas.**

O **UseBusão** é uma plataforma mobile-first para consulta de horários de transporte público. Diferente de apps estáticos, ele utiliza **web scraping** diário para garantir que os horários estejam sempre sincronizados com os sites das viações, detectando alterações automaticamente.

![Status](https://img.shields.io/badge/Status-Stable-green)
![Python](https://img.shields.io/badge/Python-3.14+-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-teal)
![License](https://img.shields.io/badge/License-MIT-purple)

---

## ✨ Funcionalidades

### 📱 Para o Usuário
- **Busca Rápida**: Encontre linhas por número ou nome (pesquisa indexada).
- **Mobile First**: Interface leve e responsiva (Bootstrap 5 + Neobrutalism).
- **Horários Agrupados**: Visualização clara de saídas (Dia útil, Sábado, Domingo).
- **Favoritos**: Salve suas rotas mais usadas (Offline-first via LocalStorage).
- **Alertas de Mudança**: Saiba quando um horário mudou recentemente.
- **Sugestões Inteligentes**: Recomendação de rotas com base na origem/destino.

### ⚙️ Backend & Admin
- **Scraping Automático**:
    - Engine baseada em **Playwright** para sites dinâmicos.
    - Parsing inteligente de **PDFs** (Viação Del Rei, DKN, Presidente).
- **Dashboard Admin**:
    - Monitoramento de acessos (Charts.js).
    - Logs de execução do scraping.
    - Controle manual de rotas (Ativar/Desativar).
    - Gerenciamento de recados/contato.
    - Horários especiais por evento (Carnaval, Natal, etc.).
    - Revisão de mudanças detectadas.
- **Alta Performance**:
    - Cache em memória (TTL) para rotas populares.
    - Paginação e Lazy Loading.
    - Banco de dados Async (SQLAlchemy 2.0).

---

## 🛠️ Stack Tecnológica

- **Linguagem**: Python 3.14
- **Framework Web**: FastAPI (ASGI)
- **Banco de Dados**: SQLite (Dev e produção atual) / PostgreSQL (suportado) via `aiosqlite`/`asyncpg`.
- **Templating**: Jinja2 (Renderização Server-Side para SEO).
- **Scraping**: Playwright, pdfplumber, httpx.
- **Agendamento**: APScheduler (Jobs assíncronos não-bloqueantes).
- **Testes**: Pytest, Pytest-Asyncio.

> **Nota operacional (produção atual):** confirmado em 13/02/2026 com
> `DATABASE_URL=sqlite+aiosqlite:///./usebusao.db`.
> Para backup pré-deploy/migration, use comandos de SQLite (não `pg_dump`).

---

## 🚀 Como Rodar Localmente

### Pré-requisitos
- Python 3.11 ou superior.
- Git.

### Passo a Passo

1. **Clone o repositório**
   ```bash
   git clone https://github.com/SeuUsuario/usebusao.git
   cd usebusao
   ```

2. **Crie o ambiente virtual**
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Linux/Mac
   # ou .venv\Scripts\activate no Windows
   ```

3. **Instale as dependências**
   ```bash
   pip install -r requirements.txt
   playwright install chromium  # Necessário para o scraper
   ```

4. **Configuração**
   Copie o arquivo de exemplo e ajuste se necessário (o padrão funciona para dev):
   ```bash
   cp .env.example .env
   ```

5. **Banco de Dados**
   Gere o banco SQLite e aplique as migrações:
   ```bash
   alembic upgrade head
   ```

   *Opcional: Popular com dados de teste*
   ```bash
   python scripts/seeding/seed_delrei.py
   ```

6. **Rodar o Servidor**
   ```bash
   uvicorn app.main:app --reload
   ```
   Acesse em: `http://localhost:8000`

---

## 🧪 Testes

O projeto possui uma suíte de testes robusta (Unitários e Integração).

```bash
# Suite completa
.venv/bin/pytest tests/ -v

# Gate de deploy (bloqueante): unit + integração, sem live scraper
.venv/bin/pytest tests/unit tests/integration -m "not live_scraper" --cov=app --cov-report=term-missing

# Só live scrapers (não bloqueante)
.venv/bin/pytest tests/integration/scrapers -m "live_scraper" -v

# Runner opcional
.venv/bin/python -m scripts.ops.run_test_suite --scope gate
```

Marcadores principais:
- `integration`: testes de integração
- `smoke`: checks rápidos de sanidade
- `e2e_admin`: fluxos ponta-a-ponta do painel
- `live_scraper`: depende de rede/site externo (não bloqueia deploy diário)

---

## 🔄 CI/CD (com trava de deploy)

- Workflow bloqueante: `.github/workflows/ci.yml`
  - Job `tests-unit-integration` (check obrigatório)
  - Job `quality-smoke`
- Workflow não bloqueante: `.github/workflows/live-scrapers-nightly.yml`
  - Execução diária dos scrapers live

Fluxo operacional:
1. `git push`
2. Aguardar checks verdes no GitHub
3. SSH no servidor e rodar:
   ```bash
   cd ~/horariobus
   .venv/bin/python -m scripts.ops.safe_pull_deploy
   ```

O script `safe_pull_deploy` bloqueia deploy se CI não estiver green, faz backup SQLite, aplica migrações, executa smoke checks e realiza rollback automático em falha.

---

## 📂 Estrutura do Projeto

```
horariobus/
├── app/
│   ├── main.py                  # Entrypoint FastAPI (ASGI)
│   ├── config.py                # Configurações via .env (Pydantic Settings)
│   ├── constants.py             # Enums e constantes globais
│   ├── custom_types.py          # Tipos customizados (SQLAlchemy)
│   ├── database.py              # Engine async e SessionLocal
│   │
│   ├── models/                  # Tabelas do Banco (SQLAlchemy 2.0)
│   │   ├── acesso.py            #   Acessos de usuários (analytics)
│   │   ├── empresa.py           #   Empresa de ônibus
│   │   ├── horario.py           #   Horário individual de uma rota
│   │   ├── horario_especial.py  #   Horários especiais por evento/rota
│   │   ├── evento_especial.py   #   Eventos com horários diferenciados
│   │   ├── evento_rota.py       #   Associação evento ↔ rota
│   │   ├── log_execucao.py      #   Logs de scraping/operações
│   │   ├── mudanca_horario.py   #   Histórico de mudanças detectadas
│   │   ├── problema_rota.py     #   Problemas reportados por usuários
│   │   ├── recado.py            #   Mensagens do formulário de contato
│   │   ├── rota.py              #   Rota de ônibus (linha)
│   │   └── system.py            #   Metadados do sistema (SyncLog)
│   │
│   ├── routers/                 # Rotas HTTP
│   │   ├── pages.py             #   Páginas públicas (index, rota, empresa, contato)
│   │   ├── rotas.py             #   API REST de rotas e horários
│   │   ├── empresas.py          #   API REST de empresas
│   │   ├── health.py            #   Healthcheck (/health)
│   │   └── admin/               #   Painel administrativo
│   │       ├── auth.py          #     Login/logout/sessões (com remember-me)
│   │       ├── dashboard.py     #     Dashboard principal + problemas
│   │       ├── horarios.py      #     Editor de horários + import/export
│   │       ├── logs.py          #     Visualização de logs do sistema
│   │       ├── recados.py       #     Gerenciamento de recados
│   │       ├── acoes.py         #     Toggle empresa/rota, scraping, export
│   │       ├── cartaz.py        #     Geração de cartaz promocional
│   │       ├── eventos.py       #     Horários especiais por evento
│   │       ├── mudancas.py      #     Revisão de mudanças de horários
│   │       └── dependencias.py  #     Auth, session, remember-me, templates
│   │
│   ├── schemas/                 # Schemas Pydantic (validação/serialização)
│   │   ├── empresa.py
│   │   ├── horario.py
│   │   ├── log_execucao.py
│   │   ├── mudanca_horario.py
│   │   └── rota.py
│   │
│   ├── scrapers/                # Drivers de coleta por empresa
│   │   ├── base.py              #   Classe base abstrata
│   │   ├── playwright_base.py   #   Base para scrapers com Playwright
│   │   ├── delrei.py            #   Viação Del Rei (PDF)
│   │   ├── dkn.py               #   DKN Transporte (PDF)
│   │   ├── edilson.py           #   Viação Edilson (Web + Gemini AI)
│   │   ├── presidente.py       #   Presidente
│   │   ├── pdf_utils.py         #   Utilitários de parsing de PDF
│   │   └── constants.py         #   Constantes dos scrapers
│   │
│   ├── services/                # Regras de negócio
│   │   ├── scraper_service.py   #   Orquestração de scraping
│   │   ├── update_manager.py    #   Detecção e aplicação de mudanças
│   │   ├── diff.py              #   Diff de horários (antes/depois)
│   │   ├── estatisticas.py      #   Métricas de acesso e analytics
│   │   ├── scheduler.py         #   APScheduler (jobs diários)
│   │   ├── gemini_service.py    #   Integração com Google Gemini AI
│   │   └── excel_service.py     #   Import/export de planilhas XLSX
│   │
│   ├── utils/
│   │   └── cache.py             # Cache em memória com TTL
│   │
│   ├── templates/               # HTML (Jinja2 SSR)
│   │   ├── base.html            #   Layout base público
│   │   ├── index.html           #   Página inicial (busca + favoritos)
│   │   ├── rota.html            #   Detalhe de uma rota
│   │   ├── empresa.html         #   Rotas de uma empresa
│   │   ├── todas_rotas.html     #   Listagem completa de rotas
│   │   ├── contato.html         #   Formulário de contato
│   │   ├── errors/              #   Páginas de erro (404, 500)
│   │   └── admin/               #   Templates do painel admin
│   │       ├── base_admin.html  #     Layout base com sidebar
│   │       ├── login.html       #     Tela de login
│   │       ├── dashboard.html   #     Dashboard com gráficos
│   │       ├── horarios.html    #     Editor de horários
│   │       ├── logs.html        #     Logs de execução
│   │       ├── problemas.html   #     Problemas reportados
│   │       ├── recados.html     #     Mensagens recebidas
│   │       ├── mudancas.html    #     Revisão de mudanças
│   │       ├── eventos*.html    #     Horários especiais por evento
│   │       └── cartaz.html      #     Gerador de cartaz
│   │
│   └── static/                  # Assets estáticos
│       ├── css/                 #   Bootstrap 5 + style.css customizado
│       ├── js/                  #   Bootstrap Bundle + favoritos.js
│       ├── img/                 #   Ícones e imagens
│       ├── manifest.json        #   PWA manifest
│       └── sw.js                #   Service Worker
│
├── alembic/                     # Migrações de banco de dados
│   └── versions/                #   Arquivos de migração
│
├── scripts/                     # Ferramentas CLI
│   ├── seeding/                 #   Popular banco (seed_delrei, seed_dkn, seed_edilson, etc.)
│   ├── manual_scrapers/         #   Executar scrapers manualmente
│   ├── maintenance/             #   Limpeza e reprocessamento
│   ├── ops/                     #   Deploy seguro, scraping produção, systemd
│   └── verification/            #   Verificação de dados e rotas
│
├── tests/                       # Testes automatizados
│   ├── unit/                    #   Testes unitários (models, scrapers, types)
│   └── integration/             #   Testes de integração (API, scrapers)
│
├── requirements.txt             # Dependências Python
├── alembic.ini                  # Configuração do Alembic
└── README.md
```

## 🔒 Segurança

- **Rate Limiting**: Proteção contra DDOS (limite por IP).
- **Privacidade**: IPs de acesso são armazenados como **Hash com Salt** (LGPD Friendly).
- **Auth Admin**: Cookie seguro + "Manter-me logado" via HMAC stateless (30 dias).
- **Anti-Spam**: Formulário de contato protegido por 5 camadas (honeypot, timestamp assinado, desafio JS, checkbox, rate limit) — sem CAPTCHA visual.
- **PWA**: Ícones adaptáveis (maskable) para Android/iOS, Service Worker para offline.
