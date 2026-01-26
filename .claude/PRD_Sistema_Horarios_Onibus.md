# PRD - Sistema de Horários de Ônibus

## 1. Visão Geral

### Problema
Sites das empresas de ônibus são difíceis de usar, especialmente no mobile. Usuários precisam navegar por múltiplos sites ruins para consultar horários.

### Solução
Plataforma web mobile-first que centraliza horários de ônibus de múltiplas empresas, com navegação intuitiva e atualizações automáticas via scraping.

### Princípios de Design
- **Mobile-first**: Otimizado para dispositivos móveis
- **Zero login**: Acesso direto e facilitado
- **Minimalista**: Design inspirado no site da Anthropic (simples, elegante, direto ao ponto)
- **Zero manutenção**: Sistema autônomo com tratamento robusto de erros
- **Custo zero**: Exceto domínio (monetizado via ads não-invasivos)

## 2. Arquitetura Técnica

### Stack
- **Frontend**: Vercel + Bootstrap 5 + Jinja2 (ou HTMX)
- **Backend**: FastAPI (Python) no Oracle Cloud Always Free
- **Database**: SQLite ou PostgreSQL
- **Scraping**: Beautiful Soup 4 ou Playwright
- **Agendamento**: APScheduler (execução semanal automática)

### Estrutura de Dados

**Hierarquia: Empresa → Rota**
- Primeiro o usuário escolhe a viação/empresa
- Dentro da empresa, escolhe a rota específica

```python
# Modelo de dados
class Empresa:
    id: int
    nome: str
    slug: str
    site_url: str
    ativa: bool
    ultima_atualizacao: datetime

class Rota:
    id: int
    empresa_id: int  # FK para Empresa
    numero: str
    nome: str  # Ex: "Centro → Praia"
    origem: str
    destino: str
    tipo: str  # "urbana", "intermunicipal", etc
    ativa: bool
    ultima_atualizacao: datetime

class Horario:
    id: int
    rota_id: int  # FK para Rota
    dia_semana: str  # "seg-sex", "sabado", "domingo"
    hora: time
    observacao: str  # opcional
```

## 3. Requisitos Funcionais

### 3.1 Frontend (Usuário)

**Navegação (Hierárquica)**
- RF01: Tela inicial com lista de empresas/viações
- RF02: Ao clicar na empresa, listar todas as rotas dessa empresa
- RF02.1: Opção "Ver todas as rotas" para listagem global
- RF03: Ao clicar na rota, exibir horários detalhados
- RF04: Breadcrumb claro: Home > Empresa > Rota

**Favoritos**
- RF05: Favoritar rotas específicas
- RF06: Exibir favoritas na home (acesso rápido)
- RF07: Armazenamento em cookies/localStorage
- RF08: Aviso visível: "Seus favoritos ficam salvos apenas neste navegador e podem ser perdidos se você limpar cookies"

**Notificações**
- RF09: Badge/indicador quando horários de rotas favoritadas mudarem
- RF10: Lista de mudanças recentes (últimos 7 dias)

**Design**
- RF11: Layout minimalista com espaçamento generoso
- RF12: Tipografia clara e hierarquia visual bem definida
- RF13: Paleta de cores neutra com acentos sutis
- RF14: 100% responsivo (mobile-first)

**Monetização**
- RF15: Anúncios não-invasivos (Google AdSense ou similar)
- RF16: Posicionamento estratégico que não atrapalhe UX

### 3.2 Backend (Scraping & API)

**Scraping Automático**
- RF17: Execução semanal automática (ex: domingo 2h da manhã)
- RF18: Scraping dos sites das empresas cadastradas
- RF19: Detecção de mudanças (diff horários antigos vs novos)
- RF20: Persistência dos dados atualizados
- RF21: Retry automático (3 tentativas com backoff exponencial)
- RF22: Validação de dados coletados antes de persistir
- RF23: Fallback: manter dados antigos se scraping falhar
- RF24: Log detalhado de cada execução (sucesso/falha/mudanças)

**API REST**
```
# Públicas
GET /api/empresas
    → [{ id, nome, slug, total_rotas }]

GET /api/empresas/{slug}
    → { id, nome, rotas: [{ id, numero, nome, origem, destino }] }

GET /api/rotas/{id}
    → { id, numero, nome, empresa, horarios_por_dia, ultima_atualizacao }

GET /api/rotas/{id}/mudancas
    → [{ data, tipo_mudanca, detalhes }]
```

**Keep-Alive (Anti-Shutdown)**
- RF25: Cron interno fazendo self-ping a cada 10min
- RF26: Health check endpoint `/health` retornando status do sistema
- RF27: UptimeRobot (ou similar) monitorando externamente

### 3.3 Painel Administrativo

**Dashboard**
- RF28: Métricas: acessos (hoje/semana/mês), total de rotas, empresas ativas
- RF29: Status da última execução de scraping
- RF30: Próxima execução programada
- RF31: Log das últimas 50 execuções (timestamp, status, rotas atualizadas)

**Logs & Erros**
- RF32: Visualizar erros de scraping (com stack trace)
- RF33: Filtrar logs por empresa, data, tipo de erro
- RF34: Exportar logs (CSV/JSON)

**Controles**
- RF35: Disparar scraping manual (botão com confirmação)
- RF36: Ativar/desativar empresas específicas
- RF37: Ativar/desativar rotas específicas

**Autenticação Admin**
- RF38: Autenticação simples (API key ou HTTP Basic Auth)

## 4. Requisitos Não-Funcionais

### Performance
- RNF01: Carregamento inicial < 2s em 3G
- RNF02: Tempo de resposta API < 200ms (p95)
- RNF03: Cache agressivo no frontend (dados estáticos)

### Disponibilidade
- RNF04: Uptime alvo: 99%
- RNF05: Sistema autônomo sem intervenção manual
- RNF06: Auto-recuperação em caso de falhas não-críticas

### Segurança
- RNF07: Sem coleta de dados pessoais
- RNF08: LGPD-compliant (aviso sobre cookies)
- RNF09: Rate limiting nas APIs públicas

### Manutenibilidade
- RNF10: Logs estruturados (JSON) com contexto completo
- RNF11: Alertas automáticos via e-mail em falhas críticas
- RNF12: Código documentado e testável

## 5. Fluxos de Navegação

### Fluxo Principal (Usuário)
```
1. Home
   ├─ Lista de empresas (cards com logo/nome)
   └─ Seção "Favoritas" (se houver)

2. Seleciona Empresa
   ├─ Breadcrumb: Home > [Nome Empresa]
   ├─ Lista de rotas da empresa
   └─ Busca/filtro de rotas

3. Seleciona Rota
   ├─ Breadcrumb: Home > [Empresa] > [Rota]
   ├─ Horários por dia da semana
   ├─ Botão "Favoritar ⭐"
   ├─ Seção "Rotas Relacionadas" (Sugestões com mesma origem/destino)
   └─ Info: "Última atualização: DD/MM/YYYY"
```

### Fluxo de Scraping (Automatizado)
```
1. Cron dispara execução semanal
2. Para cada empresa ativa:
   a. Acessa site da empresa
   b. Extrai horários de todas as rotas
   c. Valida dados (schema, consistência)
   d. Compara com dados atuais (diff)
   e. Se houver mudanças:
      - Atualiza database
      - Registra log de mudança
      - Marca rota para notificação
   f. Se falhar:
      - Retry até 3x
      - Log de erro
      - Alerta se falha persistir
3. Finaliza e registra resumo da execução
```

## 6. Tratamento de Erros

### Estratégias de Resiliência

**Scraping**
- Timeout configurável por site (30s padrão)
- Retry com backoff exponencial: 1s, 5s, 15s
- Validação de schema antes de persistir
- Fallback: manter dados antigos se scraping falhar
- Alerta via e-mail após 3 falhas consecutivas na mesma empresa

**Backend**
- Try-catch em todas as rotas críticas
- Logs estruturados: `{"level": "error", "timestamp": "...", "context": {...}, "stack_trace": "..."}`
- Graceful degradation (retornar cache se DB falhar)
- Circuit breaker para dependências externas

**Frontend**
- Mensagens de erro amigáveis e acionáveis
- Retry automático em falhas de rede (com indicador visual)
- Offline-first: cache de consultas recentes

### Monitoramento Proativo
- Health check endpoint verificado a cada 5min
- Alertas via e-mail:
  - Scraping falhou 3x consecutivas
  - Backend inativo por >10min
  - Erro crítico detectado (crash, DB down)
- Métricas rastreadas:
  - Taxa de sucesso do scraping (alvo: >95%)
  - Tempo de resposta API (alvo: <200ms p95)
  - Erros HTTP 5xx (alvo: <0.1%)

## 7. Wireframes

### Home (Mobile)
```
┌──────────────────┐
│   🚌 UseBusao     │
│   [Buscar rotas] │
├──────────────────┤
│                  │
│ ⭐ Minhas Rotas  │
│  Linha 101 • ABC │
│  06:00 07:30 09:00│
│                  │
│  Linha 205 • XYZ │
│  05:45 08:00 10:15│
│                  │
│ 📋 Empresas      │
│  🚌 ABC Viação   │
│     45 rotas     │
│                  │
│  🚌 XYZ Trans    │
│     32 rotas     │
│                  │
│  [Ad - Banner]   │
└──────────────────┘
```

### Lista de Rotas (Empresa Selecionada)
```
┌──────────────────┐
│ ← ABC Viação     │
│   [Buscar]       │
├──────────────────┤
│                  │
│ Linha 101        │
│ Centro → Praia   │
│ 🕐 Próximo: 07:30│
│                  │
│ Linha 102        │
│ Centro → Norte   │
│ 🕐 Próximo: 08:00│
│                  │
│ Linha 205        │
│ Sul → Centro     │
│ 🕐 Próximo: 06:45│
│                  │
└──────────────────┘
```

### Detalhes de Rota
```
┌──────────────────┐
│ ← Linha 101      │
│   Centro → Praia │
│   ABC Viação     │
├──────────────────┤
│ ⭐ Favoritar     │
│                  │
│ Segunda a Sexta  │
│ 06:00  07:30     │
│ 09:00  11:00     │
│ 13:30  15:00     │
│ 17:00  19:00     │
│                  │
│ Sábado           │
│ 08:00  10:00     │
│ 12:00  16:00     │
│                  │
│ Domingo          │
│ 09:00  11:00     │
│ 15:00  18:00     │
│                  │
│ ℹ️ Atualizado    │
│   20/01/2026     │
│                  │
│ [Ad - Native]    │
└──────────────────┘
```

## 8. Roadmap de Desenvolvimento

### Fase 1: MVP Backend (Semana 1)
- [ ] Setup FastAPI + Oracle Cloud
- [ ] Modelagem DB (Empresa, Rota, Horario, Log)
- [ ] Migrations (Alembic)
- [ ] API REST básica (CRUD empresas/rotas)
- [ ] Scraper para 1 empresa piloto
- [ ] Sistema de logging estruturado

### Fase 2: MVP Frontend (Semana 2)
- [ ] Setup Vercel + Bootstrap 5
- [ ] Tela: Lista de Empresas
- [ ] Tela: Lista de Rotas (por empresa)
- [ ] Tela: Detalhes de Rota (horários)
- [ ] Sistema de favoritos (localStorage + cookies)
- [ ] Aviso sobre cookies/LGPD
- [ ] Integração com API backend

### Fase 3: Automação & Admin (Semana 3)
- [ ] APScheduler (execução semanal)
- [ ] Sistema de detecção de mudanças (diff)
- [ ] Notificações de mudanças (badge no frontend)
- [ ] Dashboard admin básico (métricas + logs)
- [ ] Tratamento robusto de erros (retry, fallback)
- [ ] Keep-alive (cron interno + UptimeRobot)
- [ ] Integração com Google AdSense

### Fase 4: Polimento & Deploy (Semana 4)
- [ ] Testes end-to-end
- [ ] Otimizações de performance (cache, lazy loading)
- [ ] PWA (manifest.json, service worker)
- [ ] SEO básico (meta tags, sitemap)
- [ ] Documentação (README, API docs)
- [ ] Deploy final + monitoramento

## 9. Métricas de Sucesso

### Técnicas
- Uptime > 99%
- Taxa de sucesso do scraping > 95%
- Tempo de resposta API < 200ms (p95)
- Zero intervenções manuais por mês

### Produto
- 1000+ acessos/mês (3 meses pós-launch)
- Taxa de retorno > 30%
- 50+ rotas favoritadas (engajamento)
- Receita de ads cobrindo custos de domínio

## 10. Riscos & Mitigações

| Risco | Impacto | Mitigação |
|-------|---------|-----------|
| Sites mudarem estrutura HTML | Alto | Validação de schema + alertas + testes automáticos semanais |
| Oracle suspender conta free | Alto | Backup: Railway/Fly.io free tiers |
| Scraping bloqueado (captcha/rate limit) | Médio | User-agent rotation, delays, Playwright headless |
| Custos inesperados | Médio | Monitoramento billing, alertas, limites rígidos |
| Baixo tráfego (ads não pagam domínio) | Baixo | SEO, marketing orgânico, partnerships |

## 11. Conformidade Legal

- **LGPD**: Aviso claro sobre uso de cookies, sem coleta de dados pessoais
- **Termos de Uso**: Disclaimers sobre precisão dos horários (dados de terceiros)
- **Scraping Ético**: Respeitar robots.txt, rate limiting razoável, não sobrecarregar servidores

---

## Anexo: Especificações de API (OpenAPI)

```yaml
openapi: 3.0.0
info:
  title: UseBusao API
  version: 1.0.0

paths:
  /api/empresas:
    get:
      summary: Listar todas as empresas
      responses:
        200:
          description: Lista de empresas
          content:
            application/json:
              schema:
                type: array
                items:
                  type: object
                  properties:
                    id: { type: integer }
                    nome: { type: string }
                    slug: { type: string }
                    total_rotas: { type: integer }

  /api/empresas/{slug}:
    get:
      summary: Detalhes de uma empresa e suas rotas
      parameters:
        - name: slug
          in: path
          required: true
          schema: { type: string }
      responses:
        200:
          description: Empresa com rotas
          content:
            application/json:
              schema:
                type: object
                properties:
                  id: { type: integer }
                  nome: { type: string }
                  rotas:
                    type: array
                    items:
                      type: object
                      properties:
                        id: { type: integer }
                        numero: { type: string }
                        nome: { type: string }
                        origem: { type: string }
                        destino: { type: string }

  /api/rotas/{id}:
    get:
      summary: Detalhes de uma rota com horários
      parameters:
        - name: id
          in: path
          required: true
          schema: { type: integer }
      responses:
        200:
          description: Rota com horários
          content:
            application/json:
              schema:
                type: object
                properties:
                  id: { type: integer }
                  numero: { type: string }
                  nome: { type: string }
                  empresa: { type: object }
                  horarios:
                    type: object
                    properties:
                      seg_sex: { type: array, items: { type: string } }
                      sabado: { type: array, items: { type: string } }
                      domingo: { type: array, items: { type: string } }
                  ultima_atualizacao: { type: string, format: date-time }

  /api/rotas/{id}/mudancas:
    get:
      summary: Histórico de mudanças da rota
      parameters:
        - name: id
          in: path
          required: true
          schema: { type: integer }
      responses:
        200:
          description: Lista de mudanças
          content:
            application/json:
              schema:
                type: array
                items:
                  type: object
                  properties:
                    data: { type: string, format: date-time }
                    tipo: { type: string } # "adicao", "remocao", "alteracao"
                    detalhes: { type: string }

  /admin/dashboard:
    get:
      summary: Dashboard administrativo
      security:
        - ApiKeyAuth: []
      responses:
        200:
          description: Métricas do sistema

  /admin/scraping/trigger:
    post:
      summary: Disparar scraping manual
      security:
        - ApiKeyAuth: []
      responses:
        202:
          description: Scraping iniciado

  /health:
    get:
      summary: Health check
      responses:
        200:
          description: Sistema saudável
```

---

**Este PRD está pronto para ser usado pelo Claude Agent de desenvolvimento. Todas as especificações técnicas, requisitos funcionais e não-funcionais estão detalhados de forma clara e acionável.**
