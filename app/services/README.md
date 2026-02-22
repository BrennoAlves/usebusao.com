# Services - UseBusao

Este diretório contém a lógica de negócio da aplicação, separada dos routers e models.

## 📋 Estrutura

```
services/
├── scheduler.py        # Gerenciamento de jobs agendados (APScheduler)
├── scraper_service.py  # Orquestração de scraping
├── diff.py             # Detecção de mudanças em horários
├── update_manager.py   # Validações de segurança para atualização
├── estatisticas.py     # Coleta e análise de acessos
├── gemini_service.py   # Integração com Google Gemini AI
├── excel_service.py    # Import/export de planilhas XLSX
└── __init__.py
```

---

## 🎯 Princípios de Design

### Separação de Responsabilidades

Services encapsulam lógica de negócio complexa que:
- **Não pertence aos models** (models são apenas estrutura de dados)
- **Não pertence aos routers** (routers são apenas entrada/saída)
- **Pode ser reutilizada** em múltiplos contextos

### Dependency Injection

Services recebem dependências via construtor:

```python
class MeuService:
    def __init__(self, db: AsyncSession):
        self.db = db

# Uso
async with AsyncSessionLocal() as db:
    service = MeuService(db)
    resultado = await service.fazer_algo()
```

---

## 📚 Services Implementados

### `scheduler.py` - Gerenciamento de Jobs

**Responsabilidade**: Agendar e executar tarefas periódicas

**Jobs configurados**:
- **Scraping diário**: Todo dia às 2h (configurável)
- **Keep-alive**: A cada 10 minutos

**Padrão Singleton**:
```python
# Garante apenas uma instância do scheduler
manager = SchedulerManager()
scheduler = manager.scheduler
```

**Uso**:
```python
from app.services.scheduler import start_scheduler, stop_scheduler

# No startup da aplicação
start_scheduler()

# No shutdown
stop_scheduler()
```

**Trigger manual**:
```python
from app.services.scheduler import trigger_manual_scraping

# Scraping de todas as empresas
result = await trigger_manual_scraping()

# Scraping de uma empresa específica
result = await trigger_manual_scraping(empresa_id=1)
```

---

### `scraper_service.py` - Orquestração de Scraping

**Responsabilidade**: Coordenar o processo de scraping de múltiplas empresas

**Fluxo de execução**:
1. Buscar empresas ativas no banco
2. Para cada empresa:
   - Obter scraper apropriado
   - Executar `scrape_all()`
   - Validar dados extraídos
   - Processar através do `DiffService`
   - Atualizar banco de dados
   - Registrar log de execução

**Métodos principais**:

```python
class ScraperService:
    async def scrape_all_empresas(self) -> ScrapingResults:
        """Scraping de todas as empresas ativas."""
        
    async def scrape_empresa(self, empresa_id: int) -> ScrapingDetail:
        """Scraping de uma empresa específica."""
```

**Tratamento de erros**:
- Captura `ScraperError` e `PlaywrightScraperError`
- Logs estruturados com contexto
- Registra falhas no banco (`LogExecucao`)
- Continua scraping de outras empresas mesmo com falha

---

### `diff.py` - Detecção de Mudanças

**Responsabilidade**: Comparar horários novos com existentes e registrar mudanças

**Tipos de mudanças detectadas**:
- ✅ **Adições**: Horários que não existiam antes
- ❌ **Remoções**: Horários que foram removidos
- 🔄 **Alterações**: Mudanças em observações

**Uso**:
```python
diff_service = DiffService(db)

stats = await diff_service.compare_and_update_horarios(
    rota_id=123,
    new_horarios=[
        {"dia_semana": 0, "hora": "08:00", "observacao": None},
        {"dia_semana": 0, "hora": "09:00", "observacao": "Direto"},
    ]
)

# stats = {"adicoes": 1, "remocoes": 0, "alteracoes": 0}
```

**Limpeza automática**:
```python
# Remove mudanças antigas (padrão: >30 dias)
await diff_service.cleanup_old_changes(days=30)
```

**Consulta de mudanças recentes**:
```python
# Últimas mudanças dos últimos 7 dias
mudancas = await diff_service.get_recent_changes(days=7, limit=50)

# Filtrar por empresa
mudancas = await diff_service.get_recent_changes(empresa_id=1, days=7)
```

---

### `update_manager.py` - Validações de Segurança

**Responsabilidade**: Proteger contra sobrescrita de dados bons com dados ruins

**Problema que resolve**:
- Scraper com bug pode extrair 0 horários e deletar todos do banco
- Mudança de layout de PDF pode causar parsing incorreto
- Melhor **não atualizar** do que atualizar com dados errados

**Validações implementadas**:

#### 1. Rejeitar Rotas Sem Horários
```python
if not schedules_data:
    # Não atualiza se scraper retornou 0 horários
    # Pode ser erro de parsing
    return False
```

#### 2. Rejeitar Quedas Bruscas
```python
old_count = len(existing_route.horarios)
new_count = len(schedules_data)

if new_count < (old_count * 0.5):
    # Perdeu mais de 50% dos horários? Suspeito!
    # Bloquear atualização e alertar
    return False
```

**Logs de segurança**:
- Todas as rejeições são logadas no banco (`SyncLog`)
- Nível `ERROR` para revisão manual
- Detalhes incluem contagens antes/depois

**Uso**:
```python
from app.models import Empresa
from app.services.update_manager import RouteUpdateService

service = RouteUpdateService(db, empresa)

success = await service.update_route(
    route_data={"numero": "101", "nome": "Centro-Praia"},
    schedules_data=[{"dia_semana": 0, "hora": "08:00"}]
)

if not success:
    print("Atualização rejeitada por validação de segurança!")
```

---

### `estatisticas.py` - Analytics e Estatísticas

**Responsabilidade**: Registrar e analisar acessos ao sistema

**Privacidade**:
- IPs são hasheados com salt (LGPD-compliant)
- Não armazena dados pessoais identificáveis

**Métricas coletadas**:

#### Registro de Acesso
```python
estatisticas = EstatisticasService(db)

await estatisticas.registrar_acesso(
    rota_id=123,
    ip="192.168.1.1",          # Será hasheado
    user_agent="Mozilla/5.0..."  # Para detecção de bot
)
```

#### Estatísticas Gerais
```python
stats = await estatisticas.get_estatisticas_gerais()

# {
#   "acessos_hoje": 150,
#   "acessos_semana": 980,
#   "acessos_mes": 4200,
#   "acessos_total": 15300
# }
```

#### Rotas Mais Populares
```python
top_rotas = await estatisticas.get_rotas_populares(limit=10, days=30)

# Lista ordenada por número de acessos
# Inclui informações da rota (numero, nome, empresa)
```

#### Acessos por Dia
```python
acessos = await estatisticas.get_acessos_por_dia(days=7)

# [
#   {"data": "2026-01-20", "count": 120},
#   {"data": "2026-01-21", "count": 135},
#   ...
# ]
```

**Detecção de Bots**:
- User-agents de bots conhecidos são filtrados
- Não conta como acesso "real" para estatísticas

---

### `gemini_service.py` - Integração com Google Gemini AI

**Responsabilidade**: Edição de horários via chat com inteligência artificial

**Uso**: No editor de horários do admin, o usuário pode enviar instruções em linguagem natural (ex: "adicionar horário 14:30 nos dias úteis") e o Gemini interpreta e aplica as mudanças.

**Configuração**: Requer `GEMINI_API_KEY` e `GEMINI_MODEL` no `.env`.

---

### `excel_service.py` - Import/Export de Planilhas XLSX

**Responsabilidade**: Importar e exportar horários em formato Excel

**Funcionalidades**:
- **Export**: Gera planilha XLSX com horários de uma rota (uma aba por dia da semana)
- **Import**: Lê planilha XLSX e atualiza horários no banco
- **Validação**: Limite de linhas por aba (`MAX_XLSX_ROWS` no settings)

---

## 🔄 Interações entre Services

### Fluxo de Scraping Completo

```mermaid
graph TD
    A[Scheduler.run_scraping_job] --> B[ScraperService.scrape_all_empresas]
    B --> C{Para cada empresa}
    C --> D[Scraper.scrape_all]
    D --> E[ScraperService: Validar dados]
    E --> F[DiffService: Comparar horários]
    F --> G[UpdateManager: Validações segurança]
    G --> H{Aprovado?}
    H -->|Sim| I[Atualizar banco]
    H -->|Não| J[Log de rejeição]
    I --> K[Registrar mudanças]
    K --> L[LogExecucao]
```

### Fluxo de Acesso do Usuário

```mermaid
graph LR
    A[Usuário acessa /rota/123] --> B[Router pages.rota_page]
    B --> C[EstatisticasService.registrar_acesso]
    C --> D[Hash IP com salt]
    D --> E[Salvar no banco Acesso]
```

---

## 📝 Como Criar um Novo Service

### 1. Criar Arquivo

```python
# app/services/meu_service.py
from sqlalchemy.ext.asyncio import AsyncSession
from ..config import get_logger

logger = get_logger()

class MeuService:
    """
    Service para [descrição da responsabilidade].
    
    Este service [o que faz e por quê é necessário].
    
    Attributes:
        db: Sessão assíncrona do banco de dados
    """
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def fazer_algo(self, param: str) -> dict:
        """
        Descrição do que o método faz.
        
        Args:
            param: Descrição do parâmetro
            
        Returns:
            Estrutura de dados retornada
            
        Raises:
            ValueError: Quando param é inválido
        """
        logger.info(f"Fazendo algo com {param}")
        
        # Lógica aqui
        resultado = {"status": "ok"}
        
        return resultado
```

### 2. Adicionar ao `__init__.py` (se necessário)

```python
from .meu_service import MeuService

__all__ = ["MeuService", "DiffService", ...]
```

### 3. Testar

```python
# tests/unit/services/test_meu_service.py
import pytest
from app.services.meu_service import MeuService

@pytest.mark.asyncio
async def test_fazer_algo(test_db):
    service = MeuService(test_db)
    resultado = await service.fazer_algo("teste")
    
    assert resultado["status"] == "ok"
```

---

## ⚙️ Convenções

### Nomenclatura

- **Classe**: `NomeService` (singular, PascalCase)
- **Arquivo**: `nome_service.py` (snake_case)
- **Métodos públicos**: `fazer_algo` (snake_case, verbo+substantivo)
- **Métodos privados**: `_helper_interno` (prefixo `_`)

### Estrutura de Métodos

```python
async def metodo_service(self, param: Type) -> ReturnType:
    """
    Docstring completa.
    
    Args:
        param: Descrição
        
    Returns:
        Descrição do retorno
    """
    # 1. Validação de entrada
    if not param:
        raise ValueError("Param inválido")
    
    # 2. Lógica de negócio
    resultado = await self._processar(param)
    
    # 3. Persistência (se necessário)
    await self.db.commit()
    
    # 4. Retorno
    return resultado
```

### Logging

```python
# Início do método
logger.info(f"Iniciando operação: {contexto}")

# Sucesso
logger.info(f"Operação concluída: {resultado}")

# Erro esperado
logger.warning(f"Validação falhou: {motivo}")

# Erro inesperado
logger.error(f"Erro crítico: {e}", exc_info=True)
```

---

## 🧪 Testes de Services

### Fixtures de Teste

```python
# tests/conftest.py
@pytest.fixture
async def test_db():
    """Banco de dados em memória para testes."""
    async with AsyncSessionLocal() as db:
        yield db
        await db.rollback()
```

### Exemplo de Teste

```python
# tests/unit/services/test_diff_service.py
@pytest.mark.asyncio
async def test_detecta_adicao_horario(test_db):
    """Testa detecção de novos horários."""
    # Arrange
    rota = Rota(empresa_id=1, numero="101", nome="Teste")
    test_db.add(rota)
    await test_db.flush()
    
    diff_service = DiffService(test_db)
    
    # Act
    stats = await diff_service.compare_and_update_horarios(
        rota_id=rota.id,
        new_horarios=[{"dia_semana": 0, "hora": "08:00"}]
    )
    
    # Assert
    assert stats["adicoes"] == 1
    assert stats["remocoes"] == 0
```

---

## 🚨 Problemas Comuns

### "Service não commita mudanças"

**Causa**: Esqueceu de chamar `await db.commit()`

**Solução**:
```python
async def meu_metodo(self):
    # ... alterações no banco
    await self.db.commit()  # ✅ Necessário!
```

### "Mudanças perdidas após exceção"

**Causa**: Exceção antes do commit

**Solução**:
```python
try:
    # ... operações
    await self.db.commit()
except Exception as e:
    await self.db.rollback()  # ✅ Rollback explícito
    raise
```

### "Queries lentas"

**Causa**: N+1 queries ou falta de índice

**Solução**:
```python
# Use selectinload para eager loading
query = (
    select(Rota)
    .options(selectinload(Rota.horarios))  # ✅ Carrega tudo de uma vez
    .where(...)
)
```

---

## 📚 Referências

- [SQLAlchemy Async ORM](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [APScheduler Docs](https://apscheduler.readthedocs.io/)
- [FastAPI Dependency Injection](https://fastapi.tiangolo.com/tutorial/dependencies/)
