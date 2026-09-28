# Services - UseBusao

Este diretório contém a lógica de negócio da aplicação, separada dos routers e models.

## Estrutura

```
services/
├── scheduler.py         # Gerenciamento de jobs agendados (APScheduler)
├── scraper_service.py   # Orquestração de scraping
├── diff.py              # Detecção de mudanças em horários
├── quadro_horarios.py   # Quadro de horários da rota e próximas saídas (função pura)
├── conteudo_rota.py     # Texto e FAQ da página de rota, para SEO (função pura)
├── envio_publico.py     # Portão anti-spam dos formulários abertos (função pura)
├── estatisticas.py      # Coleta e análise de acessos
├── gemini_service.py    # Integração com Google Gemini AI
├── excel_service.py     # Import/export de planilhas XLSX
├── slug_service.py      # Resolução de slug único de rota
└── __init__.py
```

---

## Princípios de Design

### Sem OOP comportamental

Services são **funções soltas**, não classes. Classes existem apenas para dados (models, schemas).

```python
# ✅ correto — função com db como primeiro parâmetro
async def fazer_algo(db: AsyncSession, param: str) -> dict:
    resultado = await db.execute(...)
    return resultado

# ❌ errado — wrapper de classe desnecessário
class MeuService:
    def __init__(self, db):
        self.db = db

    async def fazer_algo(self, param):
        ...
```

### Injeção de dependência via parâmetro

A sessão do banco é sempre o **primeiro parâmetro** de funções que precisam de banco:

```python
async with AsyncSessionLocal() as db:
    resultado = await fazer_algo(db, param="valor")
```

---

## Services Implementados

### `scheduler.py` — Gerenciamento de Jobs

**Responsabilidade**: Agendar e executar tarefas periódicas.

**Jobs configurados**:
- **Scraping diário**: Todo dia às 2h (configurável)
- **Keep-alive**: A cada 10 minutos

```python
from app.services.scheduler import start_scheduler, stop_scheduler, trigger_manual_scraping

# No startup da aplicação
start_scheduler()

# No shutdown
stop_scheduler()

# Trigger manual
result = await trigger_manual_scraping()              # todas as empresas
result = await trigger_manual_scraping(empresa_id=1)  # empresa específica
```

`executar_scraping()` é o **adapter** do scraping: é ele que abre a sessão,
resolve as empresas e monta os colaboradores reais (registry de scrapers,
Gemini, `date.today()`) antes de chamar `scraper_service.scrape_empresas`.
Fica aqui — e não no `scraper_service` — porque é o scheduler quem tem contexto
de transação. Os imports de `app.scrapers` são locais de propósito: assim o
Playwright só entra na memória do processo quando há scraping rodando.

---

### `scraper_service.py` — Orquestração de Scraping

**Responsabilidade**: Coordenar o processo de scraping das empresas recebidas.

**Interface** — uma função só, com todos os colaboradores explícitos:

```python
from app.services.scraper_service import scrape_empresas

results = await scrape_empresas(
    db,
    empresas,                       # já buscadas por quem abriu a sessão
    obter_scraper=...,              # (Empresa) -> Scraper | None
    processar_observacoes=...,      # (str) -> Awaitable[str | None]  (Gemini)
    hoje=date.today(),              # usado no override manual de SKIP_ROUTES
)
# {"success": 3, "errors": 0, "details": [...]}
```

Nada é instanciado por dentro (sem `AsyncSessionLocal()`, sem `GeminiService()`,
sem `date.today()`): quem monta isso é `scheduler.executar_scraping`. Em troca,
o fluxo inteiro — inclusive os scrapers de verdade e o diff — é testável só
trocando os argumentos.

**Fluxo de execução**, por empresa:
1. `obter_scraper(empresa)` → `scrape_all()`
2. Pular rotas com override manual (`SKIP_ROUTES` vs `hoje`) e rotas inválidas
3. Criar/atualizar a rota, limpar observações via `processar_observacoes`
4. Processar horários via `diff.compare_and_update_horarios`
5. Registrar log de execução

**Tratamento de erros**: captura `ScraperError` (ancestral comum de
`PlaywrightScraperError`), continua as outras empresas e registra falhas no
banco (`LogExecucao`). O log de erro roda na mesma sessão do scraping; se ela
estiver inválida, `_log_execution` desfaz a transação morta e grava numa limpa
para o registro não se perder.

---

### `diff.py` — Detecção de Mudanças

**Responsabilidade**: Comparar horários novos com existentes e registrar mudanças.

**Tipos de mudanças detectadas**:
- **Adições**: Horários que não existiam antes
- **Remoções**: Horários que foram removidos
- **Alterações**: Mudanças em observações ou horário exato

```python
from app.services.diff import compare_and_update_horarios, cleanup_old_changes, get_recent_changes

stats = await compare_and_update_horarios(
    db,
    rota_id=123,
    new_horarios=[
        {"dia_semana": 0, "hora": "08:00", "observacao": None},
        {"dia_semana": 0, "hora": "09:00", "observacao": "Direto"},
    ],
)
# stats = {"adicoes": 1, "remocoes": 0, "alteracoes": 0}

# Remove mudanças com mais de 30 dias
await cleanup_old_changes(db, days=30)

# Consulta mudanças recentes
mudancas = await get_recent_changes(db, days=7, limit=50)
mudancas = await get_recent_changes(db, empresa_id=1, days=7)
```

---

### `estatisticas.py` — Analytics e Estatísticas

**Responsabilidade**: Registrar e analisar acessos ao sistema.

**Privacidade**: IPs são hasheados com salt (LGPD). Nenhum dado pessoal identificável é armazenado.

```python
from app.services.estatisticas import (
    registrar_acesso,
    get_estatisticas_gerais,
    get_rotas_populares,
    get_acessos_por_dia,
)

# Registrar visita
await registrar_acesso(db, rota_id=123, ip="192.168.1.1", user_agent="Mozilla/5.0...")

# Estatísticas gerais
stats = await get_estatisticas_gerais(db)
# {"acessos_hoje": 150, "acessos_semana": 980, ...}

# Rotas mais acessadas
top = await get_rotas_populares(db, limit=10, days=30)

# Acessos por dia
por_dia = await get_acessos_por_dia(db, days=7)
# [{"data": "2026-06-10", "count": 120}, ...]
```

---

### `gemini_service.py` — Integração com Google Gemini AI

**Responsabilidade**: Edição de horários via chat com inteligência artificial.

No editor de horários do admin, o usuário pode enviar instruções em linguagem natural (ex: "adicionar horário 14:30 nos dias úteis") e o Gemini interpreta e aplica as mudanças.

**Configuração**: Requer `GEMINI_API_KEY` e `GEMINI_MODEL` no `.env`.

---

### `excel_service.py` — Import/Export de Planilhas XLSX

**Responsabilidade**: Importar e exportar horários em formato Excel.

```python
from app.services.excel_service import export_to_xlsx, import_from_xlsx

# Exportar
xlsx_bytes = export_to_xlsx(horarios_grouped)

# Importar (lança ValueError se formato inválido ou excede max_rows)
proposed = import_from_xlsx(file_bytes, max_rows=500)

# Prévia do que a importação vai mudar: o mesmo cálculo do diff que grava
from app.services.diff import contar_mudancas
from app.services.quadro_horarios import expandir_por_periodo
diff = contar_mudancas(horarios_do_banco, expandir_por_periodo(proposed))
# {"adicoes": 2, "remocoes": 1, "alteracoes": 0}
```

---

## Interações entre Services

### Fluxo de Scraping Completo

Um caminho de escrita só: scheduler, gatilho manual do admin e
`scripts/ops/run_scraping.py` entram todos por `scheduler.executar_scraping`.

```mermaid
graph TD
    A[scheduler.run_scraping_job / admin / scripts.ops.run_scraping] --> A2[scheduler.executar_scraping: sessão + colaboradores]
    A2 --> B[scraper_service.scrape_empresas]
    B --> C{Para cada empresa}
    C --> D[Scraper.scrape_all]
    D --> E{scraper_service: dados confiáveis?}
    E -->|Queda maior que 50% ou 0 horários| J[Preserva horários e desativa rota]
    E -->|Sim| F[diff.compare_and_update_horarios]
    F --> K[Registrar MudancaHorario]
    K --> L[LogExecucao]
    J --> L
```

### Fluxo de Acesso do Usuário

```mermaid
graph LR
    A[Usuário acessa /rota/123] --> B[Router pages.rota_page]
    B --> C[estatisticas.registrar_acesso]
    C --> D[Hash IP com salt]
    D --> E[Salvar no banco Acesso]
```

---

## Como Criar um Novo Service

### 1. Criar arquivo com funções soltas

```python
# app/services/meu_service.py
from sqlalchemy.ext.asyncio import AsyncSession
from ..config import get_logger

logger = get_logger()


async def fazer_algo(db: AsyncSession, param: str) -> dict:
    """Descrição do que a função faz."""
    logger.info(f"Iniciando operação com {param}")
    resultado = await db.execute(...)
    return {"status": "ok"}
```

### 2. Adicionar ao `__init__.py` (se necessário)

```python
from .meu_service import fazer_algo
```

### 3. Testar

```python
# tests/unit/services/test_meu_service.py
import pytest
from app.services.meu_service import fazer_algo

@pytest.mark.asyncio
async def test_fazer_algo(db_session):
    resultado = await fazer_algo(db_session, param="teste")
    assert resultado["status"] == "ok"
```

---

## Convenções

### Nomenclatura

- **Arquivo**: `nome_service.py` (snake_case)
- **Funções públicas**: `fazer_algo(db, ...)` — verbo+substantivo, db primeiro
- **Funções privadas**: `_helper_interno(db, ...)` — prefixo `_`

### Estrutura de Funções

```python
async def minha_funcao(db: AsyncSession, param: str) -> dict:
    """Docstring concisa em português."""
    # 1. Validação
    if not param:
        raise ValueError("Param inválido")

    # 2. Lógica de negócio
    resultado = await _processar(db, param)

    # 3. Persistência (se necessário — caller faz o commit)
    db.add(resultado)

    return resultado
```

### Logging

```python
logger.info(f"Iniciando operação: {contexto}")
logger.warning(f"Validação falhou: {motivo}")
logger.error(f"Erro crítico: {e}", exc_info=True)
```

---

## Problemas Comuns

### "Mudanças não persistem"

**Causa**: O caller não chamou `await db.commit()`.

Services adicionam objetos à sessão (`db.add(...)`) mas **não commitam** — isso é responsabilidade do caller para permitir transações compostas.

```python
stats = await compare_and_update_horarios(db, rota_id, novos)
await db.commit()  # ✅ commit no caller
```

### "Mudanças perdidas após exceção"

```python
try:
    await fazer_algo(db, param)
    await db.commit()
except Exception:
    await db.rollback()
    raise
```

### "Queries lentas"

Use `selectinload` para evitar N+1:

```python
query = (
    select(Rota)
    .options(selectinload(Rota.horarios))
    .where(...)
)
```

---

## Referências

- [SQLAlchemy Async ORM](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [APScheduler Docs](https://apscheduler.readthedocs.io/)
- [FastAPI Dependency Injection](https://fastapi.tiangolo.com/tutorial/dependencies/)
