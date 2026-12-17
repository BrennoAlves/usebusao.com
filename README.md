# usebusao.com

Horários de ônibus de uma cidade inteira em um site só, coletados todo dia direto das viações.

**[usebusao.com](https://usebusao.com)** · em produção desde janeiro de 2026

![Telas do site: início, página de uma linha e página de um trecho](.github/assets/telas.jpg)

## O problema

Em muita cidade do interior cada viação publica o horário no próprio site e do próprio jeito, quase sempre em PDF feito para imprimir. Quem está no ponto, com o celular na mão, precisa saber de qual empresa é a linha, achar o site certo, abrir o PDF e dar zoom.

Este projeto junta tudo em um lugar. Um robô visita os sites das viações todo dia, lê os quadros de horário, guarda em um banco e avisa quando alguma coisa muda. O site só mostra o que o robô achou.

Hoje ele roda em São João del-Rei (MG) com quatro viações, mas nada no desenho é específico da cidade. Para levar a outro lugar, veja [Levar para outra cidade](#levar-para-outra-cidade).

## O que ele faz

**Para quem pega ônibus**

- Busca por número, nome da linha, bairro ou cidade
- Próxima saída em destaque, com contagem regressiva
- Horários separados por dia útil, sábado e domingo ou feriado
- Páginas de trecho, que respondem "como eu vou de A para B" juntando todas as linhas que servem
- Favoritos guardados no aparelho, sem cadastro
- Aviso quando o horário de uma linha mudou
- Funciona como app instalável e abre rápido em celular simples

**Para quem mantém**

- Coleta diária automática, com nova tentativa em caso de falha
- Comparação entre o quadro novo e o anterior, com revisão antes de publicar
- Painel de administração com registro das coletas, editor de horários e importação por planilha
- Travas contra erro de coleta, como não desativar em massa as linhas de uma viação que saiu do ar
- API de leitura para quem quiser reaproveitar os dados

## Como funciona

```
sites das viações ──► scrapers ──► comparação ──► revisão ──► banco ──► site
   (HTML e PDF)      (Playwright)   (o que mudou)   (painel)   (SQLite)  (FastAPI)
```

1. **Coleta.** Cada viação tem um scraper em `app/scrapers/`. Todos abrem o site com Playwright, porque os sites dependem de JavaScript. Os quadros em PDF passam por `pdf_utils.py`, que descobre as colunas de cada documento, já que nenhuma viação desenha a tabela igual à outra.
2. **Comparação.** `app/services/diff.py` compara o que veio com o que está publicado e classifica cada diferença como horário novo, removido ou alterado. Um PDF que não mudou é reconhecido pelo hash e nem é reprocessado.
3. **Revisão.** As mudanças aparecem no painel antes de ir ao ar. PDF lido por robô erra, e horário errado faz alguém perder o ônibus.
4. **Site.** Páginas renderizadas no servidor com Jinja2, sem framework de front-end. O quadro de horários e a próxima saída são funções puras em `app/services/quadro_horarios.py`, fáceis de testar.

## Tecnologia

| Camada | Escolha |
| --- | --- |
| Servidor | Python 3.11+, FastAPI, uvicorn |
| Banco | SQLite em produção, PostgreSQL suportado, SQLAlchemy 2.0 assíncrono, Alembic |
| Páginas | Jinja2, Bootstrap 5 e CSS próprio |
| Coleta | Playwright, pdfplumber, PyMuPDF |
| Agendamento | APScheduler |
| Testes | pytest, pytest-asyncio |
| Qualidade | ruff, bandit, gitleaks, pip-audit, ty, todos no pre-commit |

O site roda inteiro em uma máquina pequena. SQLite, cache em memória e páginas prontas no servidor bastam para o tráfego de uma cidade, e deixam o custo perto de zero.

## Rodar na sua máquina

Você precisa de Python 3.11 ou mais novo e do [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/BrennoAlves/usebusao.git
cd usebusao

uv sync                              # cria o ambiente e instala as dependências
uv run playwright install chromium   # navegador usado pela coleta
cp .env.example .env                 # defina ADMIN_API_KEY
uv run alembic upgrade head          # cria o banco

uv run python -m scripts.seeding.seed_delrei   # cadastra uma viação
uv run python -m scripts.ops.run_scraping      # busca os horários

uv run uvicorn app.main:app --reload
```

O site abre em `http://localhost:8000`.

## Testes

```bash
uv run pytest tests/unit tests/integration -m "not live_scraper" -x -q
```

Os testes marcados com `live_scraper` acessam os sites de verdade e ficam fora da rotina, para não depender da rede nem incomodar as viações.

## Estrutura

```
app/
├── main.py          cria a aplicação e registra as rotas
├── config.py        configuração lida do .env
├── models/          tabelas
├── schemas/         formatos de entrada e saída
├── routers/         páginas públicas, API, SEO e painel
├── services/        regras de negócio, em funções
├── scrapers/        um módulo por viação
├── templates/       páginas
└── static/          CSS, JavaScript e imagens
scripts/
├── seeding/         cadastro inicial das viações
├── ops/             coleta manual, deploy e exemplos de nginx e systemd
├── maintenance/     limpeza e reprocessamento
└── verification/    conferência dos dados contra a fonte
tests/               testes de unidade e de integração
alembic/             migrações do banco
```

## Levar para outra cidade

O que muda de uma cidade para outra é só a coleta. O resto não sabe de onde os horários vieram.

1. **Escreva um scraper.** Crie um módulo em `app/scrapers/` que herde de `PlaywrightBaseScraper` e implemente `parse_rotas` e `parse_horarios`. Se a viação publica PDF, reaproveite `pdf_utils.py`. Os quatro que já existem servem de exemplo, um para site em HTML e três para PDF.
2. **Registre.** Acrescente o endereço curto da viação e a classe em `SCRAPER_REGISTRY`, em `app/scrapers/__init__.py`.
3. **Cadastre a viação.** Copie um dos arquivos de `scripts/seeding/` e ajuste nome e site.
4. **Ajuste os feriados.** A lista de feriados municipais fica em `app/config.py`.
5. **Rode a coleta** e confira o resultado no painel.

Vale escrever o teste do scraper com um PDF ou HTML guardado, do jeito que os testes de `tests/unit/scrapers/` fazem. Site de viação muda sem avisar, e o teste é o que conta quando isso acontece.

## Segurança

- Painel protegido por chave, com limite de tentativas de login. A aplicação se recusa a subir em produção com a chave padrão.
- Formulários públicos com várias barreiras contra robô e limite por IP.
- IPs guardados só como hash com sal.
- Arquivos enviados são validados pelo conteúdo e regravados.
- Cabeçalhos de segurança e CSP restritiva em todas as respostas.
- Nenhum segredo no código. Tudo vem do `.env`.

Achou uma falha? Abra uma issue ou escreva pelo formulário de contato do site.

## Como este projeto foi feito

Ele começou como um experimento. A pergunta era se dava para tirar um produto do zero, rápido, com o código escrito por IA e uma pessoa só dirigindo e revisando. Em vez de testar com um sistema genérico, a escolha foi resolver um problema de verdade da cidade.

A resposta curta é que dá, com disciplina. Os testes, as checagens automáticas antes de cada commit e a revisão humana das mudanças de horário existem porque a primeira versão, feita na pressa, ensinou que eles faziam falta. A história completa está em [brennoalves.com/projetos/usebusao](https://www.brennoalves.com/projetos/usebusao/).

## Dados e viações

Os horários são informação pública, divulgada pelas próprias empresas, e este site só facilita a consulta. A coleta acontece uma vez por dia, para não pesar nos sites de origem. O projeto não tem vínculo com nenhuma viação.

Se você representa uma empresa e quer corrigir um dado, ou prefere mandar os horários direto, fale pelo [formulário de contato](https://usebusao.com/contato).

## Licença

[PolyForm Noncommercial 1.0.0](LICENSE.md). Você pode ler, rodar, estudar e adaptar para uso pessoal, comunitário, de ensino ou de pesquisa. Uso comercial não é permitido sem autorização.

Required Notice: Copyright (c) 2026 Brenno Alves (https://www.brennoalves.com)

Quer levar para a sua cidade sem fins lucrativos? Pode, e me conta. Para qualquer uso comercial, fale comigo antes.
