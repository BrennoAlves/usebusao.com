# Scripts do UseBusão

Esta pasta contém scripts utilitários para manutenção, verificação e execução manual do sistema.

## Estrutura

- **ops/**: Scripts operacionais e de deploy.
  - `run_scraping.py`: Executa o scrap completo de todas as empresas cadastradas.
  - `deploy.py`: Automação de deploy para produção.

- **seeding/**: Scripts para popular o banco inicialmente.
  - `seed_delrei.py`: Cadastra a empresa Viação Del Rei.
  - `seed_edilson.py`: Cadastra a empresa Edilson.
  - `seed_dkn.py`: Cadastra a empresa DKN.
  - `limpar_dados_teste.py`: Limpa dados de teste do banco.

- **manual_scrapers/**: Scrapers isolados para execução manual/debug.
  - `run_delrei.py`: Roda scraper específico para Del Rei (com opção de reset).
  - `run_edilson.py`: Roda scraper específico para Edilson.

- **verification/**: Scripts de verificação de integridade.
  - `verify_routes.py`: Compara banco com site em tempo real.
  - `verify_observacoes.py`: Verifica se observações foram salvas.
  - `dump_dkn.py`: Exporta dados brutos para análise.

- **maintenance/**: Scripts de manutenção de banco de dados.
  - `cleanup_routes.py`: Desativa rotas vazias.

- **temp_tests/**: Testes temporários e rascunhos de desenvolvimento.

## Como Executar

A maioria dos scripts deve ser executada como módulo Python a partir da raiz do projeto para garantir que os imports funcionem:

```bash
# Exemplo: Rodar seeding
python -m scripts.seeding.seed_delrei

# Exemplo: Rodar scraper manual
python -m scripts.manual_scrapers.run_delrei

# Exemplo: Deploy
python -m scripts.ops.deploy
```
