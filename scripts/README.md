# Scripts do UseBusão

Esta pasta contém scripts utilitários para manutenção, verificação e execução manual do sistema.

## Estrutura

- **ops/**: Scripts operacionais e de deploy.
  - `run_scraping.py`: Executa o scrap completo de todas as empresas cadastradas.
  - `safe_pull_deploy.py`: Deploy seguro por pull manual (trava CI + backup + rollback).
  - `run_test_suite.py`: Runner de testes por escopo (`gate`, `all`, `live`).
  - `deploy.py`: Script legado de automação (encaminha para o fluxo seguro no servidor).

- **seeding/**: Scripts para popular o banco inicialmente.
  - `seed_delrei.py`: Cadastra a empresa Viação Del Rei.
  - `seed_edilson.py`: Cadastra a empresa Edilson.
  - `seed_dkn.py`: Cadastra a empresa DKN.
  - `limpar_dados_teste.py`: Limpa dados de teste do banco.

- **manual_scrapers/**: Scrapers isolados para execução manual/debug.
  - `run_delrei.py`: Roda scraper específico para Del Rei (com opção de reset).
  - `run_dkn.py`: Roda scraper específico para DKN.
  - `run_edilson.py`: Roda scraper específico para Edilson.
  - `run_presidente.py`: Roda scraper específico para Presidente.

- **verification/**: Scripts de verificação de integridade.
  - `verify_routes.py`: Compara banco com site em tempo real.
  - `verify_observacoes.py`: Verifica se observações foram salvas.
  - `dump_dkn.py`: Exporta dados brutos para análise.

- **maintenance/**: Scripts de manutenção de banco de dados.
  - `cleanup_routes.py`: Desativa rotas vazias.
  - `clear_changes.py`: Limpa histórico de mudanças de horários.
  - `reprocess_observations.py`: Reprocessa observações com HTML/lixo via Gemini AI.
  - `backfill_acessos_from_nginx.py`: Importa histórico de acessos do Nginx.

## Como Executar

A maioria dos scripts deve ser executada como módulo Python a partir da raiz do projeto para garantir que os imports funcionem:

```bash
# Exemplo: Rodar seeding
python -m scripts.seeding.seed_delrei

# Exemplo: Rodar scraper manual
python -m scripts.manual_scrapers.run_delrei

# Exemplo: Deploy
python -m scripts.ops.safe_pull_deploy

# Exemplo: Ver último status de deploy seguro
python -m scripts.ops.safe_pull_deploy --status

# Exemplo: Gate de testes local
python -m scripts.ops.run_test_suite --scope gate
```
