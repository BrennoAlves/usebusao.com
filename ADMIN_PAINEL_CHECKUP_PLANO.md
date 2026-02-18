# Checkup Completo do Painel Admin (`/adoado`)

## Objetivo
Fazer um diagnóstico técnico e funcional do painel administrativo, identificar o que está quebrado/incompleto e propor um plano de evolução priorizado.

Data da análise: 2026-02-17  
Escopo: rotas e templates em `app/routers/admin/*` e `app/templates/admin/*`.

---

## 1) Inventário Atual (o que existe hoje)

Páginas principais ativas:
- Dashboard: `/adoado/` (`app/routers/admin/dashboard.py`)
- Editor de horários: `/adoado/horarios` (`app/routers/admin/horarios.py`)
- Horários especiais (eventos): `/adoado/eventos` (`app/routers/admin/eventos.py`)
- Reportes: `/adoado/problemas` (`app/routers/admin/dashboard.py`)
- Recados: `/adoado/recados` (`app/routers/admin/recados.py`)
- Logs: `/adoado/logs` (`app/routers/admin/logs.py`)
- Cartaz: `/adoado/cartaz` (`app/routers/admin/cartaz.py`)

APIs administrativas principais:
- Scraping manual: `POST /adoado/api/scraping/trigger`
- Toggle empresa/rota: `POST /adoado/api/empresas/{id}/toggle`, `POST /adoado/api/rotas/{id}/toggle`
- Resolver reporte: `POST /adoado/api/problemas/{id}/resolver`
- Export logs: `GET /adoado/api/logs/export`
- CRUD de eventos e horários especiais
- APIs de horários (carregar/salvar/exportar/importar)

---

## 2) Achados Críticos e Importantes

## P0 (quebra funcional direta)

1. Filtro de logs quebra com `empresa_id` vazio (`422`)
- Evidência:
  - Formulário envia `empresa_id=""` em `app/templates/admin/logs.html`.
  - Endpoint espera `empresa_id: int | None` em `app/routers/admin/logs.py:24`.
  - `GET /adoado/logs?empresa_id=` retorna `422` (reproduzido via TestClient).
- Impacto:
  - Filtro “Todas” e paginação com `empresa_id=` podem falhar.

2. Link da rota em “Reportes” aponta para ID errado
- Evidência:
  - `href="/rota/{{ problema.id }}"` em `app/templates/admin/problemas.html:56`.
  - Correto seria `problema.rota.id`.
- Impacto:
  - Admin clica para revisar rota e abre rota errada (ou inexistente).

## P1 (funcionalidade incompleta/quase quebrada)

3. Ação rápida “Limpar Cache” é placeholder (não limpa nada)
- Evidência:
  - `clearCache()` em `app/templates/admin/base_admin.html` só exibe toast.
  - Não existe endpoint/API de limpeza do cache TTL.
- Impacto:
  - Ação enganosa, gera falsa sensação de operação executada.

4. Ação rápida “Forçar Scraping” mostra feedback incorreto
- Evidência:
  - `triggerScraping()` espera `data.job_id` em `app/templates/admin/base_admin.html:325`.
  - Endpoint retorna estrutura de resultado (`success/errors/details`), sem `job_id` (`app/services/scheduler.py`).
- Impacto:
  - Mensagem de sucesso inconsistente (`ID: undefined`) e sem resumo útil.

5. Chat Gemini do editor está desconectado do backend
- Evidência:
  - Endpoint existe: `POST /adoado/api/gemini/horarios-chat` (`app/routers/admin/horarios.py:332`).
  - Frontend usa placeholder em `sendGeminiMessage()` sem `fetch` real (`app/templates/admin/horarios.html:864+`).
- Impacto:
  - “Assistente de horários” aparece, mas não executa edição real.

## P2 (gaps de produto e operação)

6. Falta revisão operacional de scraping “o que mudou”
- Evidência:
  - Mudanças são registradas em `mudancas_horarios` via `DiffService`.
  - Não existe tela admin dedicada para revisão/aprovação dessas mudanças.
- Impacto:
  - Dificulta auditoria e validação humana de alterações antes/depois do scraping.

7. Logs sem filtros orientados a impacto
- Estado atual:
  - Filtro por empresa/status apenas (`app/routers/admin/logs.py`).
- Gap:
  - Não filtra “apenas execuções que alteraram dados” (`rotas_atualizadas > 0` ou `horarios_atualizados > 0`).
  - Não há filtro por período explícito (ex.: 24h, 7d, intervalo customizado).
  - Sem drill-down para detalhes por rota alterada.

8. Export de logs incompleto para auditoria de mudanças
- Evidência:
  - CSV/JSON de export não inclui `rotas_atualizadas` e `horarios_atualizados` (`app/routers/admin/acoes.py`).
- Impacto:
  - Relatório externo perde contexto de impacto do scraping.

9. Template legado “controles” inconsistente e órfão
- Evidência:
  - `app/templates/admin/controles.html` usa paths antigos `/admin/...`.
  - Não há rota ativa correspondente no pacote admin atual.
- Impacto:
  - Código morto/confuso, risco de regressão futura.

10. Inconsistência visual em telas admin
- Evidência:
  - Ex.: `recados.html` usa padrão Bootstrap genérico e foge do design neobrutalista do painel.
- Impacto:
  - UX inconsistente e sensação de produto inacabado.

---

## 3) O que o painel deveria ter (visão alvo)

1. Operação diária confiável:
- Filtros robustos sem `422`.
- Ações rápidas reais (sem placeholders).
- Feedback de execução claro.

2. Auditoria de scraping:
- “O que mudou” por execução.
- Filtros por impacto.
- Possibilidade de revisão por rota/dia.

3. Fluxo editorial consistente:
- Chat Gemini funcional ou removido temporariamente.
- Ações de manutenção úteis e seguras.

4. UX/admin consistente:
- Visual uniforme no padrão do projeto.
- Menos ambiguidades em botões e mensagens.

---

## 4) Plano de Ação (priorizado)

## Fase 0 — Hotfixes de confiabilidade (1 dia)

1. Corrigir filtro de logs (`empresa_id` vazio) sem 422.
2. Corrigir link de rota em reportes para `problema.rota.id`.
3. Ajustar feedback de “Forçar Scraping” para usar payload real (`success/errors/details`).
4. Remover botão “Limpar Cache” temporariamente ou implementar endpoint real.

Critério de aceite:
- Filtros da tela de logs funcionam com “Todas”.
- Link de reporte sempre abre rota correta.
- Ações rápidas não exibem mensagens falsas.

## Fase 1 — Observabilidade de scraping (2 a 3 dias)

1. Ampliar filtros da tela de logs:
- período (`24h`, `7d`, `30d`, customizado),
- impacto (`somente com alterações`),
- operação (`scraping`, etc.).
2. Incluir `rotas_atualizadas` e `horarios_atualizados` no export CSV/JSON.
3. Adicionar coluna “Impacto” destacada (sem alterações / com alterações).

Critério de aceite:
- Em até 2 cliques, operador encontra “scrapings que alteraram dados”.
- Export traz colunas de impacto.

## Fase 2 — Tela de revisão de mudanças (3 a 5 dias)

1. Criar página “Revisão de Mudanças” no admin usando `MudancaHorario`.
2. Filtros por empresa, rota, tipo de mudança, período.
3. Agrupar por execução/data para facilitar auditoria.
4. Link de volta para rota e para log de origem.

Critério de aceite:
- Operador consegue auditar rapidamente o que foi alterado em cada ciclo.

## Fase 3 — Ações rápidas úteis (2 dias)

Substituir “ações brutas” por ações operacionais:
1. Scraping por empresa (dropdown rápido no sidebar).
2. Reprocessar observações de rotas com texto bruto (job seguro).
3. Export rápido de logs de impacto (últimos 7 dias).
4. (Opcional) limpeza seletiva de caches com endpoint real e confirmação.

Critério de aceite:
- Cada ação rápida executa uma operação real e auditável.

## Fase 4 — UX e consistência do admin (1 a 2 dias)

1. Harmonizar `recados.html` com padrão visual neobrutalista.
2. Remover template legado órfão (`controles.html`) ou reativar com rota válida.
3. Revisar microcopys e estados vazios.

Critério de aceite:
- Todas as telas admin seguem um padrão visual e de interação consistente.

---

## 5) Plano de Testes

Testes mínimos para cada entrega:
- Unit:
  - parsing/normalização de filtros da tela de logs.
- Integração:
  - `GET /adoado/logs` com e sem `empresa_id`.
  - `POST /adoado/api/scraping/trigger` com validação de payload de retorno.
- UI manual:
  - fluxos de filtros, paginação, ações rápidas e links para rota.

---

## 6) Sugestão de Ordem de Execução

1. Fase 0 imediata (destravar operação).
2. Fase 1 em seguida (ganhar visibilidade de impacto).
3. Fase 2 (revisão/auditoria robusta).
4. Fase 3 e 4 (produtividade + acabamento).

---

## 7) Observações de Arquitetura

- O admin hoje depende de sessão em memória (`_admin_sessions`), o que invalida login após restart.
- Não é bloqueador para as correções acima, mas vale registrar no backlog uma sessão persistente (Redis/DB).

