# Relatório Master de Segurança — usebusao

> Auditoria de código, servidor e Cloudflare.
> Data: 2026-06-11 · Gatilho: scan de vulnerabilidades observado nos logs da Cloudflare.
> Escopo: diagnóstico **+ correções aplicadas** (ver seção 0).

---

## 0. O que foi aplicado nesta rodada

Correções executadas em **2026-06-11**. Servidor e firewall já estão em produção;
as mudanças de **código** ainda precisam de **commit + deploy** para chegarem ao ar.

### ✅ Aplicado direto em produção (servidor / GCP)
| Item | Ação | Status |
|---|---|---|
| Firewall RDP (S1) | `default-allow-rdp` (porta 3389) **removida** via gcloud | ✅ Em produção |
| Hardening systemd (S2) | `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=full`, `ProtectKernelTunables`, `ProtectControlGroups`, `RestrictSUIDSGID` no `usebusao.service`. Serviço reiniciado, app respondendo 200, scraping preservado (ProtectHome omitido de propósito pelo Playwright em `/home/desk/.cache`) | ✅ Em produção |
| Permissão do `.env` (S8) | `chmod 600` | ✅ Em produção |
| fail2ban (S3) | Instalado + jail `sshd` (5 falhas → ban 1h), ativo e monitorando | ✅ Em produção |

### ✅ Aplicado no código (pendente de commit + deploy)
| Item | Arquivo | O que mudou |
|---|---|---|
| CORS (C2) | `app/middleware.py` | `allow_methods`/`allow_headers` agora explícitos (não mais `*`) |
| TrustedHost (C3) | `app/middleware.py`, `app/config.py` | `TrustedHostMiddleware` validando o header `Host` |
| Boot seguro (C4) | `app/main.py` | App **falha o boot** em produção se `ADMIN_API_KEY` for o default |
| Remember-me (C6) | `app/routers/admin/dependencias.py` | Janela 30d → **7d** |
| Auditoria de login (C5) | `app/routers/admin/auth.py` | Loga IP em tentativa falha e bloqueio por rate limit |
| CSP (C1) | `app/middleware.py` | Adicionado `object-src 'none'`, `base-uri`, `form-action`, `frame-ancestors`. `'unsafe-inline'` **mantido de propósito** (remover quebraria o Google AdSense) |
| Backup íntegro (S6) | `scripts/ops/backup_db.py` | `PRAGMA integrity_check` antes do upload + `/tmp` previsível trocado por `tempfile` |
| bandit + pip-audit (S4/S5) | `.pre-commit-config.yaml`, `pyproject.toml` | bandit agora cobre `scripts/` (severidade média+); novo hook `pip-audit` (CVEs). `pip-audit`: **0 vulnerabilidades** |
| Deploy legado (S4) | `scripts/ops/deploy.py` | **Removido** — usava `subprocess shell=True` (único achado HIGH do bandit); substituído pelo `safe_pull_deploy` |
| nginx versionado (S7) | `scripts/ops/nginx-usebusao.conf` | Config de produção agora versionada no repo |

**Gate verde:** 190 testes passando, `ruff` + `bandit` (média+) limpos, `pip-audit` sem CVEs.

> ⚠️ **Para as mudanças de código entrarem no ar** é preciso commitar e fazer deploy
> (`safe_pull_deploy`). Isso **não** foi feito — commit exige sua autorização explícita.

### ⏳ Handoff: Cloudflare (não aplicado)
O dashboard da Cloudflare ficou **preso no carregamento** durante toda a sessão.
Criar regras WAF/rate-limit por uma UI instável arriscaria deixar uma regra
meio-configurada bloqueando tráfego legítimo, sem como verificar. Como o **nginx
na origem já bloqueia os paths de scanner com `444`**, isso é defesa-em-profundidade
— nada fica exposto por adiar. Passo-a-passo na seção 5.

---

## 1. Resumo executivo

**Veredito do "ataque": não houve ataque real. Foi um scanner automatizado de vulnerabilidades**, comportamento de fundo constante em qualquer site exposto na internet. Não é DDoS, não houve comprometimento, e a infraestrutura barrou tudo nas camadas certas.

| Indicador | Valor (últimas 24h) | Leitura |
|---|---|---|
| Requisições totais (Cloudflare) | **10.54k** | Volume normal para o site |
| Mitigadas pela Cloudflare | **974** | Lixo bloqueado na borda |
| Servidas do cache (CF) | **8.43k** (80%) | Origem nem foi tocada |
| Servidas pela origem | **1.14k** (10,8%) | Tráfego real, baixo |
| "Suspicious activity" (CF Security Analytics) | **0** | Nada classificado como ameaça ativa |

**Postura geral de segurança: BOA para o estágio do projeto.** As defesas críticas existem e funcionam (firewall fechado, SSH só por chave, WAF da borda, ORM sem SQL injection, uploads validados). Os gaps encontrados são de **endurecimento (hardening)** e **defesa em profundidade**, não buracos abertos.

**Nota de risco consolidada: BAIXA**, com 3 itens de prioridade alta que valem correção preventiva (detalhados na seção 6).

---

## 2. Análise do incidente

O que disparou o alerta foi uma sequência de requisições de um **IP único** (`203.0.113.11`, faixa Google Cloud — bot alugado) no mesmo segundo (`08:02:21`), tentando baixar arquivos de configuração sensíveis:

```
/wp-config.php          /.netrc              /settings/local.py
/.git/...               /config/services.php /storage/logs/laravel.log
/.github/workflows/...  /server.xml          /access.log
/bitbucket-pipelines.yml ... (dezenas de paths conhecidos)
```

**Diagnóstico:** isto é *reconnaissance* — varredura cega procurando credenciais expostas (banco, API keys, `.env`). O bot dispara a mesma lista contra milhares de domínios, sem saber o que roda no servidor.

**Por que foi inofensivo:**

1. **Nenhum desses arquivos existe no servidor** — não há WordPress, Laravel nem os caminhos procurados.
2. **O nginx bloqueia esses padrões com `444`** (fecha a conexão, ~0 bytes, sem proxiar para o Python). Confirmado na config de produção:
   ```nginx
   location ~ /\.(?!well-known) { return 444; }
   location ~* ^/(wp-|wordpress|xmlrpc|phpunit|vendor/|backend/|cgi-bin/|\.env|\.git) { return 444; }
   ```
3. **A Cloudflare mitigou parte na borda** — boa fração das 974 requisições mitigadas é desse tipo de tráfego.

**Conclusão:** o pipeline de defesa funcionou exatamente como projetado. Nenhuma ação emergencial necessária.

---

## 3. Código da aplicação (`app/`)

### Pontos fortes (confirmados)
- **Zero SQL injection** — 100% das queries via SQLAlchemy ORM, parametrizadas. Nenhuma f-string/`.format()` em query.
- **Zero `eval`/`exec`/`subprocess`/`os.system`** no código da aplicação.
- **Uploads robustos** — validação por *magic bytes* (não confia na extensão), recompressão com Pillow (strip de EXIF), nome em UUID, salvos fora do webroot. Path traversal inviável.
- **Anti-spam em 5 camadas** sem CAPTCHA — honeypot, token HMAC com janela anti-replay, desafio JS, checkbox e rate-limit por IP. Rejeições retornam falso sucesso (não revela a detecção).
- **Auth admin sólida** — token de sessão `secrets.token_urlsafe(32)`, comparação *constant-time* (`hmac.compare_digest`), rate-limit de login 5/15min persistido, cookies `httponly` + `samesite=lax` + `secure` fora de debug.

### Gaps (defesa em profundidade)

| # | Item | Local | Severidade |
|---|---|---|---|
| C1 | **CSP com `'unsafe-inline'`** em `script-src` e `style-src` — reduz proteção contra XSS | `app/middleware.py` (~linhas 60-76) · confirmado no header de produção | Média |
| C2 | **CORS `allow_methods=["*"]` + `allow_headers=["*"]` com `allow_credentials=True`** | `app/middleware.py` (~184-190) | Média |
| C3 | **Sem `TrustedHostMiddleware`** — header `Host` não é validado na aplicação (mitigado por nginx/CF na frente) | `app/main.py` | Baixa |
| C4 | **`ADMIN_API_KEY` default `"change-me-in-production"`** no código — mitigado por check no lifespan, mas vale falhar o boot em produção se não trocado | `app/config.py` | Média |
| C5 | **Sem auditoria de tentativas de login falhas** (conta, mas não loga IP/hora para detecção de padrão) | `app/routers/admin/` | Baixa |
| C6 | **Remember-me com janela de 30 dias** — se o cookie vazar, vale muito tempo | `app/routers/admin/dependencias.py` | Baixa |
| C7 | **`usebusao_state.db` em plaintext** — tokens de sessão legíveis se alguém ler o arquivo (requer já ter acesso ao servidor) | `app/utils/state_store.py` | Baixa |

> Observação sobre o CSP: o `'unsafe-inline'` provavelmente é necessário hoje por causa dos scripts inline e do Google Ads. A correção ideal (nonce/hash) exige refatorar os templates — é um trabalho à parte, não um patch trivial.

---

## 4. Servidor e infraestrutura

### Confirmado em produção (evidências read-only desta auditoria)

| Verificação | Resultado | Avaliação |
|---|---|---|
| Acesso direto à origem `203.0.113.10:443` e `:80` | **timeout** (firewall bloqueia) | ✅ Correto — só a Cloudflare passa |
| Firewall GCP | `allow-cloudflare` (prio 900) ativa; `allow-http`/`allow-https` desabilitadas | ✅ Conforme projetado |
| SSH `passwordauthentication` | **no** (apenas chave) | ✅ Brute force de senha impossível |
| Tentativas de login SSH falhas (`lastb`) | ~3.851 (admin, test, pi, ubnt…) | ⚠️ Ruído de bots — **inofensivo** pois senha está desligada |
| Certificado TLS origem | válido até **2026-09-02** (82 dias) | ✅ OK; renovação automática a verificar em jul/2026 |
| nginx | bloqueio 444 de scanners, `real_ip` da CF, `/static` com cache, `client_max_body_size 6M` | ✅ Bem configurado |
| Headers de segurança (via `curl`) | HSTS, CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy todos presentes | ✅ Completos |
| Eventos `401/429` no app (24h) | 215 ocorrências | ℹ️ Normal (rate-limit/auth funcionando) |

### Gaps de infraestrutura

| # | Item | Detalhe | Severidade |
|---|---|---|---|
| S1 | **Regra de firewall `default-allow-rdp` (porta 3389) aberta para `0.0.0.0/0`** | RDP é Windows; a VM é Linux. Porta inútil exposta ao mundo — deve ser removida/desabilitada | **Alta** |
| S2 | **systemd sem hardening** | `usebusao.service` não tem `NoNewPrivileges`, `ProtectSystem`, `ProtectHome`, `PrivateTmp`, `ReadWritePaths`. Roda como `desk` (não-root) ✅, mas sem sandbox | **Alta** |
| S3 | **Sem fail2ban / sem firewall de host (ufw inativo)** | 3.851 tentativas SSH passam direto (sem efeito por causa da chave, mas poluem logs e somam egress) | Média |
| S4 | **`bandit` exclui `scripts/`** no pre-commit | Scripts de ops (deploy, backup) não passam por SAST | Média |
| S5 | **Sem scan de CVE de dependências** (pip-audit/safety) no CI | Dependências como PyMuPDF/Playwright têm histórico de CVEs de parsing | Média |
| S6 | **Backup sem verificação de integridade pós-upload** | `scripts/ops/backup_db.py` não valida checksum nem testa restore | Baixa |
| S7 | **nginx não versionado no repo** | Config crítica vive só no servidor; sem histórico/revisão | Baixa |
| S8 | **`.env` com permissão `0664` (`-rw-rw-r--`)** | Legível pelo grupo e por outros do mesmo grupo; ideal `0600` | Média |

---

## 5. Cloudflare

### Estado atual (confirmado)
- Tráfego 100% pela CF; origem isolada por firewall. ✅
- SSL/TLS Full (strict) com cert válido na origem. ✅
- HSTS, Always Use HTTPS e headers entregues na borda. ✅
- "Suspicious activity": 0 — nenhum ataque ativo classificado. ✅
- Plano **Free** — sem WAF Managed Rules; defesa depende de Custom Rules + nginx.

> A página *Security → Events* não carregou durante a auditoria (dashboard lento/looping de loading). Os números de mitigação vieram do *Security Analytics*, que carregou normalmente. Recomendo revisitar Events quando o dashboard estabilizar para amostrar a origem das 974 mitigações.

### Recomendações (plano Free permite)

| # | Item | Detalhe | Severidade |
|---|---|---|---|
| CF1 | **Custom WAF Rule para paths de scanner** | Bloquear/desafiar requisições a `wp-*`, `.env`, `.git`, `.netrc` etc. já na borda (hoje o nginx pega, mas mover para a CF poupa origem e egress) | Média |
| CF2 | **Rate Limiting Rule** | 1 regra grátis no plano Free — aplicar em rotas de POST (contato/adoção/login) como reforço ao rate-limit do app | Média |
| CF3 | **Confirmar `Bot Fight Mode` OFF** | Deve permanecer **desligado** (liga quebraria prévias de WhatsApp/Telegram — requisito do produto) | — (manter) |
| CF4 | **Min TLS version 1.2** | Conferir se está em 1.2 (o nginx já força 1.2/1.3 via certbot) | Baixa |

### Passo-a-passo para aplicar (handoff)

> O dashboard estava instável durante a auditoria; aplique quando ele carregar normal.

**CF1 — WAF Rule bloqueando scanners** (Security → WAF → Custom rules → Create rule):
- Nome: `bloqueio-scanners`
- Editor de expressão (campo "Edit expression"), cole:
  ```
  (http.request.uri.path contains "wp-") or
  (http.request.uri.path contains ".env") or
  (http.request.uri.path contains ".git") or
  (http.request.uri.path contains ".netrc") or
  (http.request.uri.path contains "xmlrpc") or
  (http.request.uri.path contains "/vendor/") or
  (http.request.uri.path contains "phpunit")
  ```
- Ação: **Block** → Deploy.

**CF2 — Rate Limiting** (Security → WAF → Rate limiting rules → Create rule):
- Nome: `limite-post`
- Expressão: `(http.request.method eq "POST")`
- Quando exceder: **10 requisições / 10 segundos** por IP → Ação **Block**, duração 60s.
- (Conservador de propósito: os formulários já têm rate-limit próprio; isto é só rede de segurança contra flood.)

**CF3 — confirmar** (Security → Settings): `Bot Fight Mode` = **Off** (manter), `Always Use HTTPS` = On.

**CF4 — conferir** (SSL/TLS → Edge Certificates): `Minimum TLS Version` = **1.2**.

---

## 6. Plano de ação priorizado

> Nada abaixo foi aplicado. Ordenado por relação risco/esforço.

### Prioridade ALTA (fazer primeiro — baixo esforço, bom retorno)

| Ação | Onde | Esforço | Risco da mudança |
|---|---|---|---|
| **S1** — Remover/desabilitar regra de firewall RDP (3389) | `gcloud compute firewall-rules delete default-allow-rdp` (local) | Baixo | Nenhum (porta inútil) |
| **S2** — Hardening do systemd (`NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `ReadWritePaths=/app/usebusao`) | `scripts/ops/usebusao.service` + aplicar no servidor | Baixo | Baixo (testar restart pós-mudança) |
| **S8** — `chmod 600 /app/usebusao/.env` | servidor | Trivial | Nenhum |

### Prioridade MÉDIA

| Ação | Onde | Esforço |
|---|---|---|
| **CF2** — Criar a Rate Limiting Rule grátis para POSTs | Cloudflare dashboard | Baixo |
| **CF1** — Custom WAF Rule para paths de scanner | Cloudflare dashboard | Baixo |
| **S3** — Instalar fail2ban (jail SSH) | servidor | Baixo |
| **S4** — Remover `scripts/` do exclude do bandit e corrigir achados | `.pre-commit-config.yaml` | Médio |
| **S5** — Adicionar `pip-audit` ao pre-commit/CI | `.pre-commit-config.yaml` | Baixo |
| **C2** — Restringir CORS (`allow_methods`/`allow_headers` explícitos) | `app/middleware.py` | Baixo |
| **C4** — Falhar boot em produção se `ADMIN_API_KEY` for o default | `app/config.py` / lifespan | Baixo |

### Prioridade BAIXA (quando sobrar tempo)

| Ação | Onde |
|---|---|
| **C1** — CSP com nonce/hash (remover `'unsafe-inline'`) | templates + `app/middleware.py` |
| **C3** — Adicionar `TrustedHostMiddleware` | `app/main.py` |
| **C5** — Logar tentativas de login falhas com IP/hora | `app/routers/admin/` |
| **C6** — Reduzir janela do remember-me (ex: 7 dias) | `app/routers/admin/dependencias.py` |
| **S6** — Verificação de integridade no backup | `scripts/ops/backup_db.py` |
| **S7** — Versionar a config do nginx no repo | novo arquivo em `scripts/ops/` |

---

## 7. O que NÃO fazer

- **Não ligar o Bot Fight Mode** da Cloudflare — quebra as prévias de link no WhatsApp/Telegram, que são essenciais para o app. (Já documentado no CLAUDE.md.)
- **Não adicionar CAPTCHA** ao formulário de contato — a decisão de design é privacidade-first com 5 camadas anti-spam sem Google reCAPTCHA. As camadas atuais são adequadas.
- **Não bloquear manualmente o IP `203.0.113.11`** — é descartável (bot alugado), já recebe 444, e bloquear IPs de scanner um a um é trabalho infinito sem ganho. A defesa por padrão de path é a correta.
- **Não desabilitar `default-allow-ssh`** (porta 22) — é seu acesso de gestão.

---

## 8. Conclusão

Não houve ataque — houve ruído de fundo da internet, e o sistema reagiu corretamente em todas as camadas (Cloudflare → firewall → nginx → app). A arquitetura de defesa está bem pensada para um projeto deste porte.

As correções recomendadas são **preventivas** e melhoram a postura de "boa" para "robusta". Os três itens de prioridade alta (firewall RDP, hardening do systemd, permissão do `.env`) são rápidos, de baixo risco e valem ser feitos na próxima janela de manutenção.
