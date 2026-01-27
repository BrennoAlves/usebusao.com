# Scripts - UseBusao

Este diretório contém scripts utilitários para desenvolvimento, manutenção e debug do projeto.

## 📁 Estrutura

```
scripts/
├── debug/          # Scripts de debug e análise
├── maintenance/    # Scripts de manutenção do banco de dados
└── *.py            # Scripts de produção (deploy, scraping, etc.)
```

---

## 🔧 Scripts de Produção

### `deploy.py`
**Propósito**: Deploy automatizado para o servidor de produção

**Como usar**:
```bash
python scripts/deploy.py
```

**O que faz**:
1. Roda testes locais
2. Faz git push
3. Conecta via SSH no servidor
4. Atualiza código (git pull)
5. Instala dependências
6. Reinicia serviço
7. Roda health checks

**Pré-requisitos**:
- SSH configurado para o servidor
- Testes passando localmente

---

### `popular_banco_delrei.py`
**Propósito**: Popular banco de dados com rotas da Viação Del Rei

**Como usar**:
```bash
python scripts/popular_banco_delrei.py
```

**Quando usar**:
- Setup inicial do banco
- Reprocessar todas as rotas da Del Rei
- Após mudanças no scraper

---

### `popular_banco_edilson.py`
**Propósito**: Popular banco de dados com rotas da Viação Edilson

**Como usar**:
```bash
python scripts/popular_banco_edilson.py
```

---

### `run_scraping.py`
**Propósito**: Executar scraping manual de todas as empresas ativas

**Como usar**:
```bash
python scripts/run_scraping.py
```

**Quando usar**:
- Testar scrapers localmente
- Forçar atualização imediata (sem esperar cron)
- Debug de problemas de scraping

---

### `verify_routes.py`
**Propósito**: Verificar consistência entre dados do banco e sites oficiais

**Como usar**:
```bash
python scripts/verify_routes.py
```

**O que faz**:
- Compara rotas no DB vs. rotas no site
- Identifica rotas só no DB (possivelmente descontinuadas)
- Identifica rotas só no site (faltando no DB)
- Detecta discrepâncias de horários

**Output**: Relatório detalhado de diferenças

---

### Outros Scripts de Seed

- `seed_delrei.py` - Cadastra empresa Del Rei no banco
- `seed_dkn.py` - Cadastra empresa DKN no banco
- `seed_edilson.py` - Cadastra empresa Edilson no banco

**Como usar**:
```bash
python scripts/seed_<empresa>.py
```

---

## 🐛 Scripts de Debug

### `debug/debug_delrei_pdf.py`
**Propósito**: Debugar parsing de PDFs da Viação Del Rei

**Como usar**:
```bash
python scripts/debug/debug_delrei_pdf.py
```

**O que faz**:
- Baixa PDF de uma rota específica
- Extrai e imprime todas as palavras detectadas
- Mostra detecção de colunas
- Útil para debugar problemas de extração de horários

**Configuração**: Edite a linha `asyncio.run(debugger.debug_route("106"))` para mudar o número da rota

---

### `debug/debug_missing_schedules.py`
**Propósito**: Identificar rotas sem horários no banco de dados

**Como usar**:
```bash
python scripts/debug/debug_missing_schedules.py
```

**Output**: Lista de rotas que não têm nenhum horário cadastrado

**Quando usar**:
- Após scraping para identificar rotas problemáticas
- Debugging de scrapers que não estão salvando horários

---

## 🔨 Scripts de Manutenção

### `maintenance/cleanup_routes.py`
**Propósito**: Desativar rotas "zumbi" (sem horários)

**Como usar**:
```bash
python scripts/maintenance/cleanup_routes.py
```

**O que faz**:
- Busca rotas sem nenhum horário cadastrado
- Marca essas rotas como `ativa=False`
- Imprime relatório de quantas rotas foram desativadas

**Quando usar**:
- Após detectar rotas descontinuadas
- Limpeza periódica do banco
- Antes de deploy para produção

**⚠️ Atenção**: Este script NÃO deleta rotas, apenas desativa. Para deletar, use o admin panel.

---

## 🧪 Scripts de Teste

### `test_dkn.py`
**Propósito**: Testar scraper da DKN isoladamente

**Como usar**:
```bash
python scripts/test_dkn.py
```

---

### `test_service_dkn.py`
**Propósito**: Testar service de scraping da DKN

---

### `verify_observacoes.py`
**Propósito**: Verificar observações extraídas dos PDFs

**Como usar**:
```bash
python scripts/verify_observacoes.py
```

**O que faz**:
- Lista todas as rotas com observações
- Imprime observações para revisão manual
- Útil para validar filtros de blacklist

---

### `verify_edilson.py`
**Propósito**: Verificar rotas da Viação Edilson

---

## 📋 Convenções

### Quando criar um novo script

1. **Script de produção** (vai rodar em prod ou é usado frequentemente):
   - Colocar em `scripts/` (raiz)
   - Adicionar documentação neste README
   - Adicionar tratamento de erros robusto
   - Adicionar logging apropriado

2. **Script de debug** (uso temporário, análise):
   - Colocar em `scripts/debug/`
   - Nome: `debug_<feature>.py`
   - Pode ser código mais "sujo"

3. **Script de manutenção** (tarefas administrativas ocasionais):
   - Colocar em `scripts/maintenance/`
   - Adicionar confirmação antes de operações destrutivas
   - Fazer backup quando apropriado

### Padrão de código

```python
"""
Breve descrição do script.

Como usar:
    python scripts/nome_script.py

O que faz:
    - Item 1
    - Item 2
"""
import asyncio
from app.config import get_settings
from app.database import AsyncSessionLocal

async def main():
    """Função principal do script."""
    settings = get_settings()
    
    async with AsyncSessionLocal() as db:
        # Seu código aqui
        pass

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 🆘 Problemas Comuns

### "ModuleNotFoundError: No module named 'app'"
**Solução**: Execute o script a partir da raiz do projeto:
```bash
# ✅ Correto
python scripts/nome_script.py

# ❌ Errado
cd scripts && python nome_script.py
```

### "Database is locked"
**Solução**: Certifique-se de que o servidor de desenvolvimento não está rodando:
```bash
# Pare o servidor primeiro
pkill -f "uvicorn app.main:app"

# Depois rode o script
python scripts/nome_script.py
```

### "Permission denied" ao executar script
**Solução**:
```bash
chmod +x scripts/nome_script.py
```

---

## 📚 Mais Informações

- **Documentação de desenvolvimento**: `.claude/memoria_desenvolvimento.md`
- **PRD do projeto**: `.claude/PRD_Sistema_Horarios_Onibus.md`
- **Guia de deploy**: `DEPLOY.md`
