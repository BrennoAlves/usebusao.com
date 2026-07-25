# Scrapers - UseBusao

Este diretório contém os scrapers que extraem horários de ônibus dos sites das empresas.

## 📋 Estrutura

```
scrapers/
├── errors.py            # Exceções compartilhadas (ScraperError)
├── playwright_base.py   # Classe base dos scrapers (renderiza com Playwright)
├── delrei.py           # Scraper da Viação Del Rei (PDF)
├── dkn.py              # Scraper da DKN Transporte (PDF)
├── edilson.py          # Scraper da Viação Edilson (HTML)
├── presidente.py      # Scraper da Presidente
├── pdf_utils.py        # Leitura dos quadros em PDF (download → horários)
├── constants.py        # Constantes dos scrapers
└── __init__.py         # Registry de scrapers
```

---

## 🏗️ Arquitetura

### Hierarquia de Classes

```
PlaywrightBaseScraper (playwright_base.py)
├── Para sites com JavaScript (Playwright headless)
    ├── DelReiScraper
    ├── DKNScraper
    ├── EdilsonScraper
    └── PresidenteScraper
```

Todos os sites das empresas dependem de JavaScript, então existe uma única base.
Não há herança entre scrapers: o que Del Rei, DKN e Presidente compartilham é a
leitura de PDF, que mora em `pdf_utils.py` como funções livres.
Um scraper puramente HTTP (httpx) existiu no passado (`base.py`) e foi removido
por não ter nenhuma subclasse — se algum dia voltar a fazer sentido, a nova base
deve herdar de `ScraperError` (em `errors.py`) para o orquestrador continuar
capturando um tipo único.

---

## 📚 Classe Base

### `PlaywrightBaseScraper` (playwright_base.py)

**Uso**: Sites com JavaScript, SPAs, ou conteúdo dinâmico

**Recursos**:
- Browser headless automation (Playwright)
- Retry automático com backoff exponencial (1s, 5s, 15s)
- Espera por seletores dinâmicos
- Timeout configurável e User-Agent customizado
- Validação de rotas e horários

**Métodos abstratos** (devem ser implementados):
```python
async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
    """Extrai lista de rotas do HTML."""

async def parse_horarios(self, html: str, rota_data: dict) -> list[HorarioScrapedData]:
    """Extrai horários de uma rota específica."""
```

Opcionais: `get_wait_selector()` e `get_horarios_wait_selector()` (seletores CSS
a aguardar antes de extrair o HTML).

**Exemplo**: Viação Del Rei usa WordPress + Elementor (precisa JS)

---

### Interface vista pelo orquestrador

`app/services/scraper_service.py` só conhece cinco membros de um scraper
(`Protocol Scraper`): entrar/sair do contexto, `scrape_all`, `validate_rota` e
`validate_horario`. Qualquer objeto com esses membros serve — é por aí que os
testes injetam scrapers em memória, sem browser (ver `tests/factories.py::FakeScraper`
e `tests/unit/scrapers/test_edilson_unit.py`).

---

## 🚌 Scrapers Implementados

### `DelReiScraper` (delrei.py)

**Empresa**: Viação Del Rei  
**Site**: https://viacaodelrei.com.br/linhas/  
**Tipo**: Intermunicipal  
**Tecnologia**: WordPress + Elementor (JavaScript)

**Estrutura do site**:
- Rotas em "flip boxes" do Elementor
- PDFs com horários: `https://viacaodelrei.com.br/linha/XXX.pdf`
- Parsing de PDF com `pdfplumber`

**Particularidades**:
- Detecção dinâmica de colunas nos PDFs
- Cada PDF tem layout diferente
- Suporte a 2 direções (ida/volta) em um PDF
- Extração de origem/destino dos PDFs
- Filtragem de rotas operadas por outras empresas

**Desafios**:
- PDFs com layouts variados
- Algumas rotas são apenas anúncios (não têm horários)
- Alguns PDFs retornam 404

---

### `DKNScraper` (dkn.py)

**Empresa**: DKN Transporte  
**Site**: https://dkntransporte.com.br/horarios  
**Tipo**: Municipal (São João del-Rei)  
**Tecnologia**: WordPress + PDF storage

**Estrutura do site**:
- PDFs hospedados em Supabase/Google Cloud
- Layout similar aos PDFs da Del Rei

**Particularidades**:
- Usa o mesmo `pdf_utils` da Del Rei; só o cabeçalho do PDF é próprio
- Diferente da Del Rei, mantém no resultado as rotas que ficaram sem horário —
  quem rejeita (e registra o erro no admin) é o `scraper_service`
- Rotas municipais (dentro da cidade)
- Menor quantidade de rotas

---

### `EdilsonScraper` (edilson.py)

**Empresa**: Viação Edilson
**Tipo**: Intermunicipal

**Particularidades**:
- Suporte a múltiplas variantes de rotas (Mococa, Iago, Direto)
- Cada variante é tratada como rota separada

---

### `PresidenteScraper` (presidente.py)

**Empresa**: Presidente
**Tipo**: Intermunicipal

**Particularidades**:
- PDFs no mesmo formato de colunas da Del Rei, lidos por `pdf_utils`
- Origem e destino saem dos rótulos "SAÍDA DE <cidade>", não do título
- Rotas em Elementor Toggle (accordion), não em flip boxes
- Ignora links que apontam para viacaodelrei.com.br (linhas transferidas)

---

## 📄 Leitura de PDF (`pdf_utils.py`)

Del Rei, DKN e Presidente publicam os horários em PDF, e todo o caminho
(baixar → palavras com coordenadas → colunas → horários) mora em `pdf_utils`
como funções livres. Cada scraper entra por um ponto só:

```python
async def parse_horarios(self, html, rota_data):
    return await horarios_do_pdf(
        rota_data,
        extrair_info=extrair_info_do_pdf,      # o que é próprio da empresa
        saida_destino_padrao="Saída do Trevo",  # rótulo do lado direito sem destino
        hashes=self.pdf_hashes,
        logger=self.logger,
    )
```

`extrair_info_do_pdf(palavras, numero) -> dict` é a única parte específica de
cada empresa: lê nome, origem, destino, descrição e observações do cabeçalho.
O resto (colunas, notas coladas nos horários, validação de HH:MM, aviso de
anomalia) é igual para todas.

---

## 🔧 Como Adicionar Novo Scraper

### 1. Criar Arquivo do Scraper

```python
# app/scrapers/minha_empresa.py
from .playwright_base import PlaywrightBaseScraper
from ..types import RotaScrapedData, HorarioScrapedData

class MinhaEmpresaScraper(PlaywrightBaseScraper):
    """Scraper para Minha Empresa de Ônibus."""
    
    def get_wait_selector(self) -> str:
        """Aguarda elementos de rotas carregarem."""
        return ".lista-rotas"  # Exemplo: seletor CSS
    
    def get_horarios_wait_selector(self) -> str:
        """Aguarda horários carregarem."""
        return ".tabela-horarios"
    
    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """
        Extrai rotas do HTML da página principal.
        
        Returns:
            Lista de dicionários com {numero, nome, origem, destino, etc.}
        """
        soup = BeautifulSoup(html, 'lxml')
        rotas = []
        
        for elemento in soup.select(".rota-item"):
            rotas.append({
                "numero": elemento.select_one(".numero").text,
                "nome": elemento.select_one(".nome").text,
                "origem": elemento.get("data-origem"),
                "destino": elemento.get("data-destino"),
            })
        
        return rotas
    
    async def parse_horarios(self, html: str, rota_data: dict) -> list[HorarioScrapedData]:
        """
        Extrai horários de uma rota específica.
        
        Args:
            html: HTML da página de horários
            rota_data: Dados da rota (numero, nome, etc.)
            
        Returns:
            Lista de horários com {dia_semana, hora, observacao}
        """
        soup = BeautifulSoup(html, 'lxml')
        horarios = []
        
        # Exemplo: extrair da tabela
        for linha in soup.select(".horario-linha"):
            horarios.append({
                "dia_semana": 0,  # Segunda-feira
                "hora": linha.select_one(".hora").text,  # "08:00"
                "observacao": None,
            })
        
        return horarios
```

---

### 2. Registrar no Registry

Edite `__init__.py`:

```python
from .minha_empresa import MinhaEmpresaScraper

SCRAPER_REGISTRY = {
    "viacao-del-rei": DelReiScraper,
    # ...
    "minha-empresa": MinhaEmpresaScraper,  # Adicionar aqui
}
```

---

### 3. Criar Script de Seed

```python
# scripts/seed_minha_empresa.py
import asyncio
from app.database import AsyncSessionLocal
from app.models import Empresa

async def main():
    async with AsyncSessionLocal() as db:
        empresa = Empresa(
            nome="Minha Empresa de Ônibus",
            slug="minha-empresa",  # Deve corresponder ao registry
            site_url="https://minhaempresa.com.br",
            ativa=True
        )
        db.add(empresa)
        await db.commit()
        print(f"✅ Empresa '{empresa.nome}' cadastrada!")

if __name__ == "__main__":
    asyncio.run(main())
```

---

### 4. Testar o Scraper

```bash
# 1. Seed da empresa
python scripts/seed_minha_empresa.py

# 2. Popular banco (testa o scraper)
python scripts/popular_banco_minha_empresa.py

# 3. Verificar rotas extraídas
python scripts/verify_routes.py
```

---

## 🐛 Debug de Scrapers

### Logs Estruturados

Todos os scrapers usam logging contextual:

```python
logger = get_context_logger(empresa_id=empresa.id, operation="scraping")
logger.info(f"Scraping iniciado para {empresa.slug}")
```

### Ferramentas de Debug

1. **Browser Screenshots** (Playwright):
   ```python
   # Em playwright_base.py
   await page.screenshot(path="debug.png")
   ```

2. **Dump HTML**:
   ```python
   # Salvar HTML para análise
   with open("page.html", "w") as f:
       f.write(html)
   ```

3. **Script de Debug de PDF**:
   ```bash
   python scripts/debug/debug_delrei_pdf.py
   ```

---

## 📊 Validação de Dados

### Validação de Rotas

```python
def validate_rota(self, rota_data: dict) -> bool:
    """Valida estrutura de dados da rota."""
    required = ["numero", "nome"]
    return all(key in rota_data for key in required)
```

### Validação de Horários

```python
def validate_horario(self, horario_data: dict) -> bool:
    """Valida estrutura de dados do horário."""
    if "dia_semana" not in horario_data:
        return False
    if "hora" not in horario_data:
        return False
        
    # Validar formato de hora
    hora = horario_data["hora"]
    return bool(re.match(r"^\d{2}:\d{2}$", hora))
```

---

## ⚠️ Problemas Comuns

### 1. "Timeout aguardando seletor"

**Causa**: Seletor CSS incorreto ou página não carrega

**Solução**:
```python
# Inspecione a página manualmente
# Verifique se o seletor existe com DevTools
def get_wait_selector(self) -> str:
    return ".elemento-correto"  # Use seletor específico
```

### 2. "Scraper retorna 0 rotas"

**Causa**: Parsing incorreto do HTML

**Solução**:
```python
# Adicione logging para debug
soup = BeautifulSoup(html, 'lxml')
elementos = soup.select(".rota")
logger.info(f"Encontrados {len(elementos)} elementos de rota")
```

### 3. "PDF não extrai horários"

**Causa**: Layout de PDF diferente do esperado

**Solução**:
- Use `scripts/debug/debug_delrei_pdf.py` como base
- Inspecione palavras extraídas do PDF
- Ajuste lógica de detecção de colunas

---

## 🔄 Ciclo de Vida do Scraping

```mermaid
graph TD
    A[Scheduler dispara job] --> A2[scheduler.executar_scraping abre a sessao]
    A2 --> B[scraper_service.scrape_empresas]
    B --> C{Para cada empresa recebida}
    C --> D[obter_scraper]
    D --> E[scraper.scrape_all]
    E --> F[parse_rotas]
    F --> G{Para cada rota}
    G --> H[parse_horarios]
    H --> I[DiffService: comparar com DB]
    I --> J[Atualizar banco de dados]
    J --> K[Registrar mudanças]
    K --> L[Log de execução]
```

---

## 📝 Checklist para Novo Scraper

- [ ] Analisar site da empresa
- [ ] Criar arquivo `app/scrapers/nome_empresa.py`
- [ ] Implementar `parse_rotas()`
- [ ] Implementar `parse_horarios()`
- [ ] Adicionar ao registry (`__init__.py`)
- [ ] Criar script de seed
- [ ] Criar script de população
- [ ] Testar localmente
- [ ] Validar dados extraídos
- [ ] Adicionar tratamento de erros específicos
- [ ] Documentar particularidades no código

---

## 📚 Referências

- [Playwright Docs](https://playwright.dev/python/)
- [BeautifulSoup Docs](https://www.crummy.com/software/BeautifulSoup/bs4/doc/)
- [pdfplumber Docs](https://github.com/jsvine/pdfplumber)
- [httpx Docs](https://www.python-httpx.org/)
