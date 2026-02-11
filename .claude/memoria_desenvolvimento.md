# Memória de Desenvolvimento - UseBusao

> Documento de trabalho para servir como memoria do projeto.
> Ultima atualizacao: 2026-02-11 (Refatoração e Reorganização do Código)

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
│   ├── comandos.md       # Referencia de comandos
│   └── memoria_desenvolvimento.md
├── alembic/              # Migrations do banco
├── app/
│   ├── models/           # Modelos SQLAlchemy
│   ├── routers/          # Endpoints da API
│   │   ├── admin/        # Painel admin (pacote)
│   │   │   ├── __init__.py
│   │   │   ├── dependencias.py  # Auth, sessões, rate limiting
│   │   │   ├── auth.py          # Login/Logout
│   │   │   ├── dashboard.py     # Dashboard + Problemas
│   │   │   ├── acoes.py         # Toggle, scraping, logs
│   │   │   └── horarios.py      # Editor, XLSX, Gemini
│   │   ├── empresas.py   # API de empresas
│   │   ├── rotas.py      # API de rotas
│   │   ├── pages.py      # Páginas públicas
│   │   └── health.py     # Health check
│   ├── schemas/          # Schemas Pydantic
│   ├── scrapers/         # Scrapers de sites
│   ├── services/         # Logica de negocio
│   ├── static/           # CSS, JS, imagens
│   ├── templates/        # Templates Jinja2
│   ├── utils/            # Utilitários (cache)
│   ├── main.py           # Entry point FastAPI
│   ├── config.py         # Configuracoes
│   ├── constants.py      # Constantes e enums
│   ├── custom_types.py   # TypedDicts
│   └── database.py       # Conexao com banco
├── scripts/              # Scripts utilitarios
│   ├── maintenance/      # Limpeza de dados
│   ├── manual_scrapers/  # Disparos manuais
│   ├── ops/              # Deploy, scraping e service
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

### Sessão 11 - 2026-02-10 (Rewrite DelRei Scraper - Detecção de Headers)
**Objetivo**: Resolver problemas recorrentes de classificação de colunas no scraper de PDFs da Del Rei.
**Branch**: `feature/layout-text-extraction`

- **Problema original**: Abordagem por coordenadas X (`extract_words`) com heurísticas geométricas quebrava em várias rotas. Headers compostos como "SEGUNDA À SEXTA-FEIRA" eram contados duas vezes, divisão esquerdo/direito era imprecisa.
- **Abordagem testada e descartada**: `extract_text(layout=True)` + parsing por posição de caractere. Posições de caractere do layout text são imprecisas e não proporcionais às coordenadas PDF reais.
- **Solução final**: Manteve `extract_words()` com melhorias significativas:

#### Mudanças em `app/scrapers/delrei.py`
1. **`_extrair_posicoes_headers()`** (novo): Agrupa palavras em linhas e processa headers compostos com sistema de "consumed indices":
   - "SEGUNDA À SEXTA-FEIRA" → um único `seg_sex` (consome À, SEXTA-FEIRA)
   - "DOMINGO E FERIADO" → um único `domingo` (consome E, FERIADO)
   - Filtro de case: só detecta palavras que são MAIÚSCULAS no PDF original (evita falsos positivos em texto de legenda como "opera apenas de segunda a sábado")

2. **`_calcular_divisao_x()`** (reescrito): 3 estratégias em ordem de prioridade:
   - **Pares de headers**: Se o mesmo tipo aparece 2x (ex: SEG@50 e SEG@350), o split deve estar entre eles. Usa constraint intersection de todos os pares.
   - **Labels SAÍDA**: Ponto médio de duas palavras SAÍDA na mesma linha.
   - **Análise de gaps**: Maior gap entre headers próximo ao centro da página (fallback).

3. **Espelhamento de colunas**: Quando só um lado tem colunas mas há evidência de dois lados (SAÍDA), espelha as colunas para o lado oposto. Resolve PDFs com header único centralizado (ex: rota 117).

4. **`_encontrar_nota_adjacente()`** (reescrito): Detecta anotações inline (ex: "TIJ.REF.", "S.EST.DKN") adjacentes a horários usando coordenadas X/Y diretas com lista de palavras ignoradas inline.

#### Mudanças em `app/scrapers/constants.py`
- Removidas constantes não utilizadas: `PDF_COLUMN_X_TOLERANCE`, `PDF_LINE_Y_TOLERANCE`, `ANNOTATION_X_MAX_GAP`, `ANNOTATION_Y_TOLERANCE`.

#### Mudanças em `tests/unit/scrapers/test_delrei_unit.py`
- Adicionados 4 testes novos: compound headers (SEGUNDA À SEXTA-FEIRA, DOMINGO E FERIADO), divisão por pares de headers, fallback SAÍDA.
- Todos os 22 testes passam.

#### Validação completa (14 rotas ativas)
Comparação branch nova vs main — **100% idêntico** em todas as rotas:

| Rota | Total | Seg-Sex | Sab | Dom | Status |
|------|-------|---------|-----|-----|--------|
| 100  | 529   | 470     | 37  | 22  | IDENTICAL |
| 101  | 473   | 420     | 35  | 18  | IDENTICAL |
| 103  | 545   | 470     | 49  | 26  | IDENTICAL |
| 104  | 5     | 5       | 0   | 0   | IDENTICAL |
| 105  | 10    | 10      | 0   | 0   | IDENTICAL |
| 108  | 114   | 90      | 16  | 8   | IDENTICAL |
| 109  | 334   | 290     | 26  | 18  | IDENTICAL |
| 110  | 78    | 70      | 8   | 0   | IDENTICAL |
| 115  | 71    | 65      | 6   | 0   | IDENTICAL |
| 116  | 16    | 15      | 1   | 0   | IDENTICAL |
| 117  | 20    | 20      | 0   | 0   | IDENTICAL |

#### Bugs corrigidos
1. **Rota 115**: Texto de legenda lowercase ("segunda", "sábado,") detectado como header falso → fix: filtro `w['text'] == w['text'].upper()`.
2. **Rota 117**: Header único centralizado criava colunas só no lado esquerdo → fix: espelhamento automático.
3. **Rota 110**: SAÍDA labels produziam divisão incorreta → fix: estratégia de pares de headers com prioridade máxima.
4. **Geral**: Headers compostos double-counted → fix: sistema de consumed indices.

### Sessão 12 - 2026-02-11 (Redesign Admin Panel - Neobrutalist Style)
**Objetivo**: Redesign completo do painel administrativo para alinhar com a identidade visual Neobrutalist do site público.

#### Mudanças em `app/templates/admin/base_admin.html`
- Reescrita total do layout base admin com sidebar, header e footer Neobrutalist.
- Integração de fontes (Space Grotesk, Inter) e variáveis CSS do design system.
- Classes utilitárias: `.content-card`, `.stat-box`, `.btn-brutal`, `.btn-brutal-outline`, `.table-brutal`.

#### Mudanças em `app/templates/admin/dashboard.html`
- Cards de estatísticas com estilo brutal (bordas grossas, sombras sólidas).
- Dois gráficos lado a lado: **Acessos** (barras) e **Visitantes Únicos** (linha).
- Tabela de Top Rotas com estilo `.table-brutal`.
- Seções de Reportes Recentes e Alertas de Sync.

#### Mudanças em `app/templates/admin/horarios.html`
- Editor de horários com chat panel e tabela editável estilizados.
- Tabs customizadas (`.nav-tabs-brutal`) para Dias Úteis / Sábado / Domingo.
- Diff view para mudanças do Gemini com legendas visuais.
- Badge animado de alterações não salvas.

#### Mudanças em `app/templates/admin/problemas.html`
- Tabela de reportes com filtros (Pendentes/Resolvidos/Todos) estilizados.
- Cards de relato com ícone de citação e toggle de status com feedback visual.
- Paginação brutal com bordas grossas.

#### Mudanças em `app/templates/admin/logs.html`
- Migrado de `base.html` para `base_admin.html` (agora usa layout admin correto).
- Filtros e tabela de logs com estilo Neobrutalist.
- Badges de status coloridos e dropdown de exportação.

#### Mudanças em `app/services/estatisticas.py`
- Novo método `get_visitantes_por_dia()`: retorna visitantes únicos por dia (distinct `ip_hash`).

#### Mudanças em `app/routers/admin.py`
- Adicionado `visitantes_por_dia` ao contexto do template do dashboard.

#### Bug corrigido
- **Chart.js infinite resize**: Canvas sem container de altura fixa causava loop infinito de redimensionamento. Fix: wrapper `div` com `position: relative; height: 280px`.

### Sessão 13 - 2026-02-11 (Refatoração e Reorganização do Código)
**Objetivo**: Melhorar organização, clareza e manutenibilidade sem quebrar funcionalidade.

#### Fase 1: Limpeza de Código Morto
- Removidos `scripts/temp_tests/` e `scripts/debug/` (scripts de debug temporários)
- Removido `tests/scrapers/` (diretório vazio duplicado)
- Removida classe `ExampleScraper` de `base.py` (placeholder nunca usado)
- Removido `test_rota.py` (teste trivial)
- Movido `test_api_sanity.py` → `tests/integration/`

#### Fase 2: Reorganização do Router Admin
- `admin.py` (774 linhas monolíticas) dividido em pacote `admin/` com 5 módulos:
  - `dependencias.py`: sessões, auth, rate limiting
  - `auth.py`: login, logout
  - `dashboard.py`: dashboard + problemas
  - `acoes.py`: toggle empresa/rota, scraping, logs
  - `horarios.py`: editor de horários, XLSX, Gemini AI
- Imports de `require_api_auth` corrigidos em `empresas.py` e `rotas.py`

#### Fase 3: Docstrings em Português
- 20+ módulos receberam docstrings de módulo em português brasileiro
- Cobertura: core, routers, services, scrapers, admin

#### Fase 4: Documentação
- `comandos.md` reescrito de 3 linhas para referência completa (~200 linhas)
- `memoria_desenvolvimento.md` atualizado com estrutura atual e nova sessão

#### Validação
- Import do app: ✅ OK
- Testes: 62 passed, 0 falhas

---

## 14. Status Atual

O sistema encontra-se na versão **2.0 RC (Release Candidate)**.
- **Estável**: Sim.
- **Testado**: Sim (62 testes passando — unitário + integração).
- **Documentado**: Sim (README + Memoria + Comandos + Release Notes).
- **Pronto para Deploy**: Sim.
- **Admin Panel**: Redesign Neobrutalist completo, router reorganizado em pacote.
- **Código**: Refatorado com docstrings em português, sem código morto.

### Próximos Passos Sugeridos
1. Extrair CSS/JS inline dos templates (especialmente `base.html` 44KB).
2. Expandir cobertura de testes (routers, services, models).
3. Transformar `redesign.md` em guia de design system prático.
4. Configurar monitoramento (Sentry).
5. Avaliar migração para PostgreSQL se tráfego aumentar.
6. Adicionar mais empresas (Scrapers).
