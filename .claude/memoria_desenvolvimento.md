# Memória de Desenvolvimento - UseBusao

> Documento de trabalho para servir como memoria do projeto.
> Ultima atualizacao: 2026-01-27 (Refatoração v2.0 completa)

---

## 1. Visão Geral do Projeto (v2.0)

**UseBusao** é um sistema de horários de ônibus mobile-first com scraping automático. O objetivo é fornecer uma interface simples para consulta de horários de ônibus de diversas empresas, com atualizações automáticas diárias.

### Stack Tecnológica
- **Backend**: FastAPI (Python 3.14+)
- **Banco de Dados**: SQLite (dev) / PostgreSQL (prod) via SQLAlchemy 2.0 (asyncio)
- **Frontend**: Jinja2 Templates + Bootstrap 5 (Neobrutalisme Style)
- **Scraping**: Playwright + pdfplumber (PDF scrape)
- **Agendamento**: APScheduler (Async)
- **Testes**: Pytest + Pytest-Asyncio

---

## 2. Estrutura de Arquivos Final

```
usebusao/
├── .claude/              # Documentacao do projeto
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
│   ├── maintenance/      # Limpeza de dados
│   ├── manual_scrapers/  # Disparos manuais
│   ├── seeding/          # Carga inicial
│   └── verification/     # Validação de integridade
├── tests/                # Testes Automatizados
│   ├── unit/             # Testes de unidade
│   └── integration/      # Testes de integração
├── .env.example          # Template de configuracao
├── alembic.ini           # Configuracao Alembic
├── README.md             # Guia do usuario
└── requirements.txt      # Dependencias Python
```

---

## 13. Histórico de Sessões

### Sessão 9 - 2026-01-27 (Fase 5: Testes Automatizados)
**Objetivo**: Garantir estabilidade do core do sistema.

- **Reestruturação de Testes**:
  - Separação em `tests/unit` e `tests/integration`.
  - Migração de testes antigos para nova estrutura.
- **Coverage**:
  - `DelReiScraper`: Cobertura de lógica de parsing de PDF (Unitário).
  - `Models`: Testes de defaults do SQLAlchemy.
  - `Types`: Validação de constantes.
- **Resultado**: Suíte estável rodando com `pytest`.

### Sessão 10 - 2026-01-27 (Fase 6: Otimizações @ Performance)
**Objetivo**: Melhorar performance de leitura e escalabilidade.

- **Banco de Dados**:
  - Adicionado índice em `Acesso.ip_hash` (`ix_acessos_ip_hash`).
  - Resolvido conflito de migração Alembic (`observacoes`).
- **Caching**:
  - Criado decorator `TTLCache` (in-memory, sem Redis por enquanto).
  - Cache de 1h para "Rotas Populares".
  - Cache de 5min para "Mudanças Recentes".
- **Frontend/API**:
  - Implementada paginação na rota `/rotas` (limit=50).
  - Adicionados controles de navegação (Anterior/Próxima).
- **Validação**:
  - Criado `validation_plan.md` e executado E2E com navegador.
  - Confirmada estabilidade do servidor `uvicorn`.

---

## 14. Status Atual (Pós Refatoração)

O sistema encontra-se na versão **2.0 RC (Release Candidate)**.
- **Estável**: Sim.
- **Testado**: Sim (Unitário + E2E smoke).
- **Documentado**: Sim (README + Memoria + Release Notes).
- **Pronto para Deploy**: Sim.

### Próximos Passos Sugeridos
1. Configurar monitoramento (Sentry).
2. Avaliar migração para PostgreSQL se tráfego aumentar.
3. Adicionar mais empresas (Scrapers).
