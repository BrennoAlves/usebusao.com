# Comandos — UseBusao

> Referência completa de comandos para desenvolvimento, operação e manutenção do projeto.
> Todos os comandos devem ser executados **na raiz do projeto** (`horariobus/`).

---

## 🚀 Servidor de Desenvolvimento

```bash
# Iniciar o servidor local (hot reload habilitado)
.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Acessar: http://localhost:8000
# Admin:   http://localhost:8000/adoado
# Docs:    http://localhost:8000/docs (apenas com DEBUG=true)
```

**Quando usar:** Desenvolvimento diário. O `--reload` reinicia automaticamente quando arquivos mudam.

---

## 🧪 Testes

```bash
# Rodar TODOS os testes
.venv/bin/pytest tests/ -v

# Testes unitários apenas
.venv/bin/pytest tests/unit/ -v

# Testes de integração apenas
.venv/bin/pytest tests/integration/ -v

# Gate bloqueante do deploy (sem live scraper)
.venv/bin/pytest tests/unit tests/integration -m "not live_scraper" --cov=app --cov-report=term-missing

# Testes live dos scrapers (não bloqueantes no deploy diário)
.venv/bin/pytest tests/integration/scrapers -m "live_scraper" -v

# Runner opcional
.venv/bin/python -m scripts.ops.run_test_suite --scope gate

# Com relatório de cobertura
.venv/bin/pytest tests/ --cov=app --cov-report=term-missing

# Teste específico (por nome)
.venv/bin/pytest tests/unit/scrapers/test_delrei_unit.py -v

# Teste por keyword
.venv/bin/pytest tests/ -k "test_compound_header" -v
```

**Quando usar:** Sempre antes de deploy. Para decisão de liberação de produção, use o comando do **gate bloqueante**.

---

## 🗃️ Banco de Dados (Alembic)

```bash
# Criar uma nova migration (após alterar models)
.venv/bin/alembic revision --autogenerate -m "descricao da mudanca"

# Aplicar migrations pendentes
.venv/bin/alembic upgrade head

# Ver migration atual
.venv/bin/alembic current

# Ver histórico de migrations
.venv/bin/alembic history

# Reverter última migration
.venv/bin/alembic downgrade -1

# Marcar o banco como atualizado (sem rodar migrations)
# Usar quando o schema já está correto mas o alembic não sabe
.venv/bin/alembic stamp head
```

**Quando usar:** Toda vez que alterar um model SQLAlchemy. Crie a migration, revise o arquivo gerado e depois aplique.

---

## 🌱 Seeding (Carga Inicial de Empresas)

Cada empresa precisa ser cadastrada no banco antes do primeiro scraping.

```bash
# Cadastrar Viação Del Rei
.venv/bin/python -m scripts.seeding.seed_delrei

# Cadastrar DKN Transporte
.venv/bin/python -m scripts.seeding.seed_dkn

# Cadastrar Viação Edilson
.venv/bin/python -m scripts.seeding.seed_edilson

# Limpar TODOS os dados de teste (reset completo)
# ⚠️  CUIDADO: apaga empresas, rotas, horários, logs e acessos
.venv/bin/python -m scripts.seeding.limpar_dados_teste
```

**Quando usar:** Ao configurar o projeto pela primeira vez ou após um reset do banco. Cada script é idempotente — se a empresa já existe, pula a criação.

---

## 🕷️ Scraping Manual

```bash
# Scraping completo de TODAS as empresas ativas
.venv/bin/python -m scripts.ops.run_scraping

# Scraping individual por empresa (cria empresa + scrape + salva)
.venv/bin/python -m scripts.manual_scrapers.run_delrei
.venv/bin/python -m scripts.manual_scrapers.run_dkn
.venv/bin/python -m scripts.manual_scrapers.run_edilson
.venv/bin/python -m scripts.manual_scrapers.run_presidente
```

**Diferença entre `run_scraping` e `manual_scrapers/`:**

| | `scripts.ops.run_scraping` | `scripts.manual_scrapers.run_*` |
|---|---|---|
| **Propósito** | Simular o scraping diário automático | Popular o banco do zero para uma empresa |
| **Dependência** | Empresa já deve existir (via seed) | Cria a empresa se não existir |
| **Uso do DiffService** | Sim (registra mudanças) | Não (insere direto) |
| **Quando usar** | Testar o fluxo automático | Setup inicial ou pós-reset do banco |

> **Scraping automático:** O scheduler APScheduler roda diariamente no horário configurado em `.env` (`SCRAPING_CRON_HOUR`). Não é necessário rodar manualmente em produção.

---

## 🔧 Manutenção

```bash
# Limpar rotas sem horários (rotas-fantasma)
.venv/bin/python -m scripts.maintenance.cleanup_routes

# Limpar histórico de mudanças de horários
# Útil para resetar alertas de "horário alterado" por ter dados antigos incorretos
.venv/bin/python -m scripts.maintenance.clear_changes

# Reprocessar observações sujas via Gemini AI
# Identifica observações com HTML/links/lixo e reprocessa via AI
.venv/bin/python -m scripts.maintenance.reprocess_observations

# Modo dry-run (apenas mostra o que seria processado, sem alterar)
.venv/bin/python -m scripts.maintenance.reprocess_observations --dry-run

# Backfill de acessos a partir de logs do Nginx
.venv/bin/python -m scripts.maintenance.backfill_acessos_from_nginx
```

**Quando usar:**
- `cleanup_routes`: Após scraping que criou rotas sem horários (avisos, links quebrados)
- `clear_changes`: No lançamento de nova versão com dados anteriores incorretos
- `reprocess_observations`: Quando observações estão com HTML ou formatação ruim
- `backfill_acessos_from_nginx`: Para importar histórico de acessos do Nginx

---

## ✅ Verificação de Dados

```bash
# Comparar dados do banco vs site em tempo real (Del Rei)
# Gera relatório markdown com diferenças
.venv/bin/python -m scripts.verification.verify_routes

# Verificar scraper da Edilson (execução isolada sem salvar no banco)
.venv/bin/python -m scripts.verification.verify_edilson

# Dump dos horários DKN do banco (para inspeção visual)
.venv/bin/python -m scripts.verification.dump_dkn

# Listar observações de todas as rotas no banco
.venv/bin/python -m scripts.verification.verify_observacoes
```

**Quando usar:** Para validar que os scrapers estão extraindo dados corretos. Especialmente útil após mudanças no código de scraping.

---

## 🚢 Deploy

```bash
# Fluxo recomendado em produção (manual SSH com trava automática)
cd ~/horariobus
.venv/bin/python -m scripts.ops.safe_pull_deploy

# Ver último bloqueio/erro/rollback
.venv/bin/python -m scripts.ops.safe_pull_deploy --status

# Dry-run (valida checks, sem aplicar)
.venv/bin/python -m scripts.ops.safe_pull_deploy --dry-run
```

**O que faz:**
1. `git fetch origin` e resolve SHA de `origin/main`
2. Consulta checks do GitHub para o SHA alvo (check obrigatório `tests-unit-integration`)
3. Se checks não estiverem green, **bloqueia** o deploy
4. Faz backup SQLite
5. `git pull --ff-only` + `alembic upgrade head`
6. Reinicia serviço e roda smoke checks (`/health`, `/`, `/adoado/login`)
7. Em falha pós-deploy, executa rollback automático (código + banco + restart)

**Pré-requisito:** Ter o SSH host `usebusao` configurado em `~/.ssh/config`.

### Backup do banco antes do deploy (produção atual)

> Em produção (confirmado em 13/02/2026), o projeto está com SQLite:
> `DATABASE_URL=sqlite+aiosqlite:///./usebusao.db`

```bash
# Backup rápido por cópia
cp /home/ubuntu/horariobus/usebusao.db /tmp/usebusao_pre_deploy_$(date +%F_%H%M).db

# Backup consistente via sqlite3
sqlite3 /home/ubuntu/horariobus/usebusao.db ".backup '/tmp/usebusao_pre_deploy_$(date +%F_%H%M).db'"
```

> Não usar `pg_dump` enquanto a produção estiver em SQLite.

---

## 📦 Setup do Ambiente

```bash
# Criar virtualenv
python3 -m venv .venv

# Ativar virtualenv
source .venv/bin/activate

# Instalar dependências
pip install -r requirements.txt

# Instalar Playwright (necessário para scrapers DKN e Edilson)
playwright install chromium

# Copiar configuração
cp .env.example .env
# Editar .env com suas configurações (especialmente ADMIN_API_KEY)

# Inicializar banco
venv/bin/alembic upgrade head

# Popular banco com empresas
venv/bin/python -m scripts.seeding.seed_delrei
venv/bin/python -m scripts.seeding.seed_dkn
venv/bin/python -m scripts.seeding.seed_edilson

# Primeiro scraping
venv/bin/python -m scripts.ops.run_scraping
```

---

## ⚙️ Variáveis de Ambiente Importantes

| Variável | Descrição | Padrão |
|---|---|---|
| `DEBUG` | Habilita docs da API e logs detalhados | `true` |
| `DATABASE_URL` | URL de conexão do banco | `sqlite+aiosqlite:///./usebusao.db` |
| `ADMIN_API_KEY` | Senha do painel admin | `change-me-in-production` |
| `SCHEDULER_ENABLED` | Habilita scraping automático | `true` |
| `SCRAPING_CRON_HOUR` | Hora do scraping diário (0-23) | `2` |
| `TRUSTED_PROXY_IPS` | IPs confiáveis para proxy headers | `["127.0.0.1"]` |
| `MAX_XLSX_ROWS` | Limite de linhas em uploads XLSX | `500` |
| `GEMINI_API_KEY` | Chave da API Gemini (para edição AI) | — |

> Ver `.env.example` para a lista completa com documentação.

---

## 🔄 Serviço em Produção (systemd)

```bash
# Reiniciar o serviço
sudo systemctl restart usebusao

# Ver status
sudo systemctl status usebusao

# Ver logs em tempo real
sudo journalctl -u usebusao -f --no-pager -n 50

# Parar o serviço
sudo systemctl stop usebusao

# Iniciar o serviço
sudo systemctl start usebusao
```

---

## 🔍 Comandos Úteis de Debug

```bash
# Checar se o app importa sem erros
venv/bin/python -c "from app.main import app; print('OK')"

# Verificar qual migration está aplicada
venv/bin/alembic current

# Abrir banco SQLite diretamente
sqlite3 usebusao.db ".tables"
sqlite3 usebusao.db "SELECT id, slug, ativa FROM empresas;"

# Ver logs do servidor em produção
ssh usebusao "journalctl -u usebusao -f --no-pager -n 50"
```
