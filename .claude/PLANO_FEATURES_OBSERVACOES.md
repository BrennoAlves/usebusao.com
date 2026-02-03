# Plano de Implementação: Notas de Horários + Observações de Rota via Gemini

## Resumo

Duas features relacionadas:
1. **Notas inline nos horários** — Capturar anotações como "EL/EST", "UNIPTAN" que aparecem ao lado de horários específicos nos PDFs/HTML
2. **Observações de rota processadas por Gemini** — Extrair as legendas do rodapé dos PDFs e usar Gemini para filtrar/estruturar o conteúdo útil

---

## Feature 1: Notas Inline nos Horários

### Problema Atual
- O parser do DelRei (`delrei.py:215`) usa `re.match(r'^\d{2}:\d{2}$', texto)` — só aceita horários puros
- No PDF, "EL/EST" aparece como palavra separada próxima ao horário (mesma linha Y, X adjacente)
- O campo `observacao` do `Horario` já é usado para agrupamento de direção ("Saída da Cidade" / "Saída do Trevo") e **não pode ser reutilizado**
- Tentar usar o eixo X para capturar as notas junto com os horários causou bugs porque a maioria dos horários NÃO tem nota

### Solução: Campo novo `nota` + Busca por proximidade Y

#### 1.1 Migration: Adicionar campo `nota` na tabela `horarios`
```
Arquivo: alembic/versions/xxxx_add_nota_to_horarios.py
```
- Novo campo: `nota VARCHAR(100) NULLABLE`
- Armazena a sigla da nota inline (ex: "EL/EST", "UNIPTAN", "UNIPTAN/REF.")

#### 1.2 Atualizar Model `Horario`
```
Arquivo: app/models/horario.py
```
- Adicionar: `nota: Mapped[str | None] = mapped_column(String(100), nullable=True)`

#### 1.3 Atualizar `HorarioScrapedData`
```
Arquivo: app/custom_types.py
```
- Adicionar: `nota: NotRequired[str | None]`

#### 1.4 Lógica de extração de notas nos scrapers PDF (DelRei + DKN)

**Abordagem: Two-pass no loop de palavras**

```
Arquivos: app/scrapers/delrei.py, app/scrapers/dkn.py
```

**Passo 1** — Antes do loop de palavras, construir um índice de "palavras não-horário" agrupadas por linha Y:
```python
# Indexar todas as palavras por linha Y (tolerância de 5px)
# Filtrar: só palavras que NÃO são horários (HH:MM) e NÃO são headers
```

**Passo 2** — Quando encontrar um horário (HH:MM), buscar palavras na mesma linha Y com X próximo (à direita do horário, dentro de ~50px):
```python
# Para cada horário encontrado:
#   1. Pegar todas palavras na mesma faixa Y (±5px)
#   2. Filtrar palavras com x0 > horario.x1 (à direita) e x0 < horario.x1 + 80
#   3. Se encontrar texto não-numérico, é a nota
#   4. Ignorar textos que são headers de coluna conhecidos
```

**Por que funciona**: A nota sempre aparece À DIREITA do horário, na mesma linha. Horários sem nota simplesmente não terão nada nessa região. Não precisa mexer na lógica de colunas.

**Exemplo do PDF**:
```
07:05  EL/EST     ← "EL/EST" está na mesma Y, X ligeiramente à direita de "07:05"
07:20              ← Nada à direita, nota = None
```

#### 1.5 Scraper Edilson (HTML)

```
Arquivo: app/scrapers/edilson.py
```

O Edilson já extrai observações do HTML (tags `<span class="tag">`). Atualmente salva em `observacao`. Precisa separar:
- `observacao` continua sendo a direção/via (ex: "Via Mococa")
- `nota` recebe qualquer anotação inline extra (se existir no HTML da Edilson)

**Nota**: Verificar se Edilson tem notas inline separadas das tags de via. Se as tags `<span class="tag">` são exatamente as "vias" (Via Mococa, Via Iago), pode não haver notas inline separadas. Nesse caso, a mudança no Edilson é mínima — só adicionar `nota: None` nos dicts.

#### 1.6 Atualizar DiffService
```
Arquivo: app/services/diff.py
```
- Incluir campo `nota` na criação de novos `Horario` e na comparação de mudanças
- Detectar alterações de nota como tipo "alteracao"

#### 1.7 Atualizar UI (se aplicável)
- Exibir a nota ao lado do horário na tabela (ex: "07:05 *EL/EST*")
- A nota deve ser linkável à legenda da rota (Feature 2)
- A nota deve ser visivel mas sutil, mantendo o desgin do app

---

## Feature 2: Observações de Rota via Gemini

### Problema Atual
- O `_extrair_observacoes()` atual usa regex para linhas começando com "OBS/LEGENDA/ATENÇÃO"
- As legendas reais são mais estruturadas (ex: "EL/EST: SAINDO DO ELVAS, O ÔNIBUS PASSARÁ...")
- Contêm informação mista: útil (itinerários, variações) + lixo (promoções, telefones, links)

### Solução: Extração bruta melhorada + processamento Gemini

#### 2.1 Configuração do Gemini
```
Arquivo: app/config.py
```
- Adicionar setting: `gemini_api_key: str = ""`
- Adicionar setting: `gemini_model: str = "gemini-2.0-flash"` (mais barato/rápido)
- Adicionar setting: `gemini_enabled: bool = True`

```
Arquivo: .env
```
- Adicionar: `GEMINI_API_KEY=sua-chave-aqui`

#### 2.2 Serviço Gemini
```
Arquivo (novo): app/services/gemini_service.py
```

Responsabilidades:
- Receber texto bruto das legendas/observações
- Enviar ao Gemini com prompt estruturado
- Retornar resultado processado
- Fallback: retornar texto bruto se API falhar

**Prompt para o Gemini**:
```
Você é um assistente que analisa observações de linhas de ônibus.
Receba o texto bruto abaixo e:
1. Identifique cada sigla/label e sua descrição
2. Filtre APENAS informações úteis para o passageiro (itinerário, pontos de parada, dias de funcionamento, variações de rota)
3. REMOVA: telefones, emails, sites, propagandas, datas de versão, referências a links
4. Retorne em formato JSON: [{"sigla": "EL/EST", "descricao": "Saindo do Elvas até a Estação via Linha 100"}]

Texto bruto:
{texto}
```

**Retorno esperado** (salvo no campo `observacoes` da Rota):
```
EL/EST: Saindo do Elvas até a Estação via Linha 100 - Cidade/Trevo (operada pela DKN)
EST/EL: Saindo da Estação até o Elvas via Linha 100 - Cidade/Trevo (operada pela DKN)
UNIPTAN/GOUVEA: Saindo do UNIPTAN via Bahamas Mix, Linha 100 - Cidade/Trevo até Av. Maria Alves Barbosa (apenas dias letivos)
UNITPAN: Saindo da Av. Maria Alves Barbosa via Linha 100 até UNIPTAN (apenas dias letivos)
UNITPAN/REF.: Reforço saindo da Av. Maria Alves Barbosa via Linha 100 até UNIPTAN (apenas dias letivos)
```

#### 2.3 Melhorar extração bruta no scraper
```
Arquivos: app/scrapers/delrei.py, app/scrapers/dkn.py
```

O `_extrair_observacoes()` atual é muito restritivo (só pega linhas com "OBS/LEGENDA"). Melhorar para:
1. Identificar a **região de legendas** do PDF (geralmente abaixo dos horários, antes do rodapé com telefones)
2. Capturar **todas** as linhas dessa região, não só as que começam com keywords
3. Concatenar e enviar ao Gemini como texto bruto

**Heurística para região de legendas**:
- Começa após a última linha de horários (último `\d{2}:\d{2}`)
- Termina antes de linhas com telefones/emails/sites (regex: `TEL|SITE|WWW|@|\.COM`)
- Inclui linhas que começam com labels em CAPS seguidas de `:` (ex: "EL/EST:")

#### 2.4 Integração no fluxo de scraping
```
Arquivos: app/scrapers/delrei.py, app/scrapers/dkn.py
```

No método `_parse_pdf_horarios_from_bytes()` ou `_extract_info_from_pdf()`:
1. Extrair texto bruto das legendas (melhorado conforme 2.3)
2. Chamar `GeminiService.processar_observacoes(texto_bruto)`
3. Salvar resultado em `rota_data["observacoes"]`
4. Se Gemini falhar → salvar texto bruto como fallback

#### 2.5 Scraper Edilson
```
Arquivo: app/scrapers/edilson.py
```
- Verificar se a página HTML do Edilson tem seção de legendas/observações
- Se sim, extrair e passar pelo mesmo fluxo Gemini
- Se não, feature não se aplica ao Edilson

#### 2.6 Cache/Rate Limiting do Gemini
- O scraping roda 1x/dia (cron às 2h)
- Com ~20-30 rotas, serão ~20-30 chamadas ao Gemini por execução
- O content_hash já evita reprocessar PDFs inalterados
- Não precisa de cache adicional — o hash já resolve

---

## Ordem de Implementação

### Fase 1: Infraestrutura (sem quebrar nada)
1. Migration: campo `nota` em `horarios`
2. Atualizar model `Horario` + `HorarioScrapedData`
3. Atualizar `DiffService` para incluir `nota`
4. Configuração Gemini no `config.py`
5. Criar `GeminiService`

### Fase 2: Notas inline (Feature 1)
6. Implementar two-pass no DelRei scraper
7. Implementar two-pass no DKN scraper
8. Adaptar Edilson scraper (se aplicável)
9. Testes unitários para extração de notas

### Fase 3: Observações via Gemini (Feature 2)
10. Melhorar `_extrair_observacoes()` (extração bruta ampliada)
11. Integrar Gemini no fluxo de scraping
12. Implementar fallback (texto bruto se Gemini falhar)
13. Testes com PDFs reais

### Fase 4: UI
14. Exibir notas inline ao lado dos horários
15. Exibir observações processadas na página da rota
16. Linkar nota do horário → legenda da rota

---

## Riscos e Mitigações

| Risco | Mitigação |
|-------|-----------|
| Gemini retorna formato inesperado | Validar JSON response, fallback para texto bruto |
| Notas inline com posicionamento irregular no PDF | Tolerância Y configurável, log de palavras não-classificadas |
| Custo da API Gemini | Usar gemini-2.0-flash (barato), content_hash evita chamadas repetidas |
| Nota inline confundida com header de coluna | Manter lista de termos de header para ignorar (SEGUNDA, SÁBADO, etc.) |
| Edilson não tem notas inline separadas | Verificar antes, se não tem → `nota: None` é suficiente |

---

## Dependências Novas

- `google-generativeai` — SDK oficial do Gemini para Python
- Variável de ambiente: `GEMINI_API_KEY`
