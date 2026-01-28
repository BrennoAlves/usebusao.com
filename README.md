# 🚌 UseBusão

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
    - Parsing inteligente de **PDFs** (Viação Del Rei, DKN).
- **Dashboard Admin**:
    - Monitoramento de acessos (Charts.js).
    - Logs de execução do scraping.
    - Controle manual de rotas (Ativar/Desativar).
- **Alta Performance**:
    - Cache em memória (TTL) para rotas populares.
    - Paginação e Lazy Loading.
    - Banco de dados Async (SQLAlchemy 2.0).

---

## 🛠️ Stack Tecnológica

- **Linguagem**: Python 3.14
- **Framework Web**: FastAPI (ASGI)
- **Banco de Dados**: SQLite (Dev) / PostgreSQL (Prod) via `aiosqlite`/`asyncpg`.
- **Templating**: Jinja2 (Renderização Server-Side para SEO).
- **Scraping**: Playwright, pdfplumber, httpx.
- **Agendamento**: APScheduler (Jobs assíncronos não-bloqueantes).
- **Testes**: Pytest, Pytest-Asyncio.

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
# Rodar todos os testes
pytest

# Rodar apenas testes unitários
pytest tests/unit/
```

---

## 📂 Estrutura do Projeto

```
usebusao/
├── app/
│   ├── models/       # Tabelas do Banco (SQLAlchemy)
│   ├── routers/      # Rotas da API e Páginas
│   ├── services/     # Regras de Negócio (Scraping, Diff, Stats)
│   ├── scrapers/     # Drivers de Coleta (DelRei, DKN)
│   ├── templates/    # HTML (Jinja2)
│   └── static/       # Assets (CSS, JS, Imagens)
├── alembic/          # Migrações de Banco
├── scripts/          # Ferramentas de Manutenção CLI
└── tests/            # Testes Automatizados
```

## 🔒 Segurança

- **Rate Limiting**: Proteção contra DDOS (limite por IP).
- **Privacidade**: IPs de acesso são armazenados como **Hash com Salt** (LGPD Friendly).
- **Auth**: Painel Admin protegido por autenticação via Cookie Seguro.


