# Relatório de Segurança - HorarioBus

**Data:** Janeiro 2026
**Versão analisada:** 1.0.0
**Escopo:** Análise focada em projeto comunitário de pequena escala

---

## Resumo Executivo

O HorarioBus é um sistema bem estruturado para consulta de horários de ônibus. A análise identificou **8 vulnerabilidades** que precisam de atenção, sendo a maioria de fácil correção. O código já implementa boas práticas como rate limiting, hashing de IPs para privacidade, e uso de ORM (SQLAlchemy) que previne SQL Injection.

| Criticidade | Quantidade |
|-------------|------------|
| Alta        | 2          |
| Média       | 4          |
| Baixa       | 2          |

---

## 1. API de Escrita Sem Autenticação

**Criticidade:** ALTA

**Descrição:**
Os endpoints de criação e atualização de empresas e rotas estão expostos sem autenticação. Qualquer pessoa pode modificar os dados do sistema.

**Arquivos afetados:**
- `app/routers/empresas.py:113-156`
- `app/routers/rotas.py:182-224`

**Teste realizado:**
```bash
# Tentativa de criar uma empresa sem autenticação
curl -X POST http://localhost:8000/api/empresas \
  -H "Content-Type: application/json" \
  -d '{"nome": "Empresa Falsa", "slug": "fake"}'

# Resultado: 201 Created - dados inseridos sem autenticação
```

**Correção sugerida:**

Adicionar dependência de autenticação nos endpoints de escrita:

```python
# app/routers/empresas.py

from ..routers.admin import verify_session
from fastapi import Cookie

async def require_admin(admin_token: str | None = Cookie(None)):
    """Dependência para exigir autenticação admin."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Autenticação necessária")
    return True

@router.post("/empresas", response_model=EmpresaResponse, status_code=201)
async def create_empresa(
    empresa_data: EmpresaCreate,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(require_admin)  # Adicionar esta linha
):
    # ... resto do código
```

---

## 2. Cookie de Sessão Sem Flag `secure`

**Criticidade:** ALTA

**Descrição:**
O cookie de autenticação admin não possui a flag `secure`, permitindo que seja transmitido em conexões HTTP não criptografadas.

**Arquivo afetado:**
- `app/routers/admin.py:126-132`

**Teste realizado:**
```python
# Inspeção do código de criação do cookie
response.set_cookie(
    key="admin_token",
    value=token,
    httponly=True,      # OK - previne acesso via JavaScript
    max_age=86400,
    samesite="lax"      # OK - proteção básica contra CSRF
    # FALTANDO: secure=True
)
```

**Correção sugerida:**

```python
# app/routers/admin.py - função admin_login

from ..config import get_settings
settings = get_settings()

response.set_cookie(
    key="admin_token",
    value=token,
    httponly=True,
    secure=not settings.debug,  # True em produção
    max_age=86400,
    samesite="lax"
)
```

---

## 3. CORS Muito Permissivo

**Criticidade:** MÉDIA

**Descrição:**
A configuração `cors_origins: ["*"]` permite requisições de qualquer origem, facilitando ataques CSRF e vazamento de dados.

**Arquivos afetados:**
- `app/config.py:23`
- `app/main.py:52-58`

**Teste realizado:**
```bash
# Requisição de origem externa
curl -X GET http://localhost:8000/api/empresas \
  -H "Origin: https://site-malicioso.com"

# Resultado: Access-Control-Allow-Origin: * (permite qualquer origem)
```

**Correção sugerida:**

```python
# app/config.py
cors_origins: list[str] = ["https://horariobus.app"]  # Domínio de produção

# .env (para desenvolvimento)
CORS_ORIGINS=["http://localhost:8000","http://127.0.0.1:8000"]
```

---

## 4. Senha Admin Padrão no Código

**Criticidade:** MÉDIA

**Descrição:**
A senha padrão `change-me-in-production` está hardcoded no código. Se o arquivo `.env` não for configurado, o sistema ficará vulnerável.

**Arquivo afetado:**
- `app/config.py:41`

**Teste realizado:**
```bash
# Tentativa de login com senha padrão
curl -X POST http://localhost:8000/adoado/login \
  -d "passkey=change-me-in-production"

# Se .env não estiver configurado: acesso concedido
```

**Correção sugerida:**

```python
# app/config.py

import secrets

class Settings(BaseSettings):
    # Gera senha aleatória se não configurada (força configuração manual)
    admin_api_key: str = secrets.token_urlsafe(32)

# app/main.py - adicionar verificação no startup
@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()

    # Alerta se senha padrão estiver em uso
    if "change-me" in settings.admin_api_key.lower():
        logger.warning("⚠️  ADMIN_API_KEY não configurada! Configure no .env")

    # ... resto do código
```

---

## 5. Sessão Não Invalidada no Logout

**Criticidade:** MÉDIA

**Descrição:**
O logout apenas remove o cookie do navegador, mas não invalida o token no servidor. Um atacante que capturou o token pode continuar usando-o.

**Arquivo afetado:**
- `app/routers/admin.py:140-145`

**Teste realizado:**
```python
# Código atual do logout
@router.get("/logout")
async def admin_logout():
    response = RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)
    response.delete_cookie("admin_token")  # Remove do navegador
    return response
    # Token ainda válido em _admin_sessions!
```

**Correção sugerida:**

```python
# app/routers/admin.py

@router.get("/logout")
async def admin_logout(admin_token: str | None = Cookie(None)):
    """Logout admin - invalida sessão no servidor."""
    # Invalidar token no servidor
    if admin_token and admin_token in _admin_sessions:
        del _admin_sessions[admin_token]

    response = RedirectResponse(url=f"{ADMIN_PREFIX}/login", status_code=303)
    response.delete_cookie("admin_token")
    return response
```

---

## 6. Documentação da API Exposta em Produção

**Criticidade:** MÉDIA

**Descrição:**
Os endpoints `/docs` e `/redoc` estão habilitados, facilitando a descoberta de vulnerabilidades por atacantes.

**Arquivo afetado:**
- `app/main.py:42-48`

**Teste realizado:**
```bash
# Acesso à documentação
curl http://localhost:8000/docs
# Resultado: Swagger UI com todos os endpoints documentados
```

**Correção sugerida:**

```python
# app/main.py

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Sistema de horários de ônibus",
    # Desabilitar em produção
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
    lifespan=lifespan,
)
```

---

## 7. Rate Limit com Memory Leak

**Criticidade:** BAIXA

**Descrição:**
O dicionário de rate limiting cresce indefinidamente com novos IPs, podendo causar uso excessivo de memória ao longo do tempo.

**Arquivo afetado:**
- `app/main.py:62-98`

**Teste realizado:**
```python
# Análise do código
class RateLimitMiddleware:
    def __init__(self, ...):
        self.requests: dict[str, list[float]] = {}  # Nunca limpa IPs antigos
```

**Correção sugerida:**

```python
# app/main.py

import time

class RateLimitMiddleware:
    def __init__(self, app, requests_limit: int = 100, window_seconds: int = 60):
        self.app = app
        self.requests_limit = requests_limit
        self.window_seconds = window_seconds
        self.requests: dict[str, list[float]] = {}
        self.last_cleanup = time.time()
        self.cleanup_interval = 300  # Limpar a cada 5 minutos

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            current_time = time.time()

            # Limpeza periódica de IPs inativos
            if current_time - self.last_cleanup > self.cleanup_interval:
                self._cleanup_old_entries(current_time)
                self.last_cleanup = current_time

            # ... resto do código existente

    def _cleanup_old_entries(self, current_time: float):
        """Remove IPs sem atividade recente."""
        ips_to_remove = [
            ip for ip, times in self.requests.items()
            if not times or (current_time - max(times)) > self.window_seconds * 2
        ]
        for ip in ips_to_remove:
            del self.requests[ip]
```

---

## 8. Hash de IP Sem Salt

**Criticidade:** BAIXA

**Descrição:**
O hash de IP para privacidade não usa salt, tornando-o vulnerável a rainbow tables. Um atacante pode pré-computar hashes de todos os IPs possíveis.

**Arquivo afetado:**
- `app/services/estatisticas.py:16-19`

**Teste realizado:**
```python
# Código atual
@staticmethod
def hash_ip(ip: str) -> str:
    return hashlib.sha256(ip.encode()).hexdigest()[:16]

# Teste: mesmo IP sempre gera mesmo hash
hash_ip("192.168.1.1")  # Sempre retorna o mesmo valor
```

**Correção sugerida:**

```python
# app/services/estatisticas.py

import hashlib
import os

class EstatisticasService:
    # Salt gerado uma vez e armazenado (pode ser variável de ambiente)
    _ip_salt: str | None = None

    @classmethod
    def _get_salt(cls) -> str:
        if cls._ip_salt is None:
            # Em produção, usar variável de ambiente
            cls._ip_salt = os.environ.get("IP_HASH_SALT", "horariobus-2024")
        return cls._ip_salt

    @staticmethod
    def hash_ip(ip: str) -> str:
        """Hash IP com salt para privacidade."""
        salt = EstatisticasService._get_salt()
        return hashlib.sha256(f"{salt}{ip}".encode()).hexdigest()[:16]
```

---

## Boas Práticas Já Implementadas

O projeto já implementa várias boas práticas de segurança:

| Prática | Localização | Descrição |
|---------|-------------|-----------|
| ORM (SQLAlchemy) | `app/database.py` | Previne SQL Injection |
| Rate Limiting | `app/main.py:62-98` | Limita requisições por IP |
| Rate Limiting de Login | `app/routers/admin.py:39-67` | Bloqueia brute force |
| Session Tokens Seguros | `app/routers/admin.py:70-74` | Usa `secrets.token_urlsafe` |
| Cookie HttpOnly | `app/routers/admin.py:129` | Previne acesso via XSS |
| Cookie SameSite | `app/routers/admin.py:131` | Proteção contra CSRF |
| Jinja2 Auto-Escape | Templates | Previne XSS por padrão |
| Admin URL Obscura | `/adoado/*` | Dificulta descoberta |
| Hashing de IPs | `app/services/estatisticas.py` | Privacidade do usuário |

---

## Checklist de Deploy

Antes de colocar em produção, verifique:

- [ ] Configurar `ADMIN_API_KEY` com senha forte no `.env`
- [ ] Configurar `CORS_ORIGINS` com domínios permitidos
- [ ] Definir `DEBUG=false`
- [ ] Usar HTTPS (necessário para cookie `secure`)
- [ ] Adicionar `IP_HASH_SALT` no `.env`
- [ ] Proteger endpoints de escrita da API
- [ ] Revisar permissões do arquivo `.env` (somente leitura pelo app)

---

## Conclusão

O HorarioBus demonstra boas práticas de desenvolvimento, especialmente para um projeto feito com "vibe coding". As vulnerabilidades encontradas são comuns em projetos desse tipo e de fácil correção. A prioridade deve ser:

1. **Urgente:** Proteger APIs de escrita com autenticação
2. **Importante:** Adicionar flag `secure` ao cookie
3. **Recomendado:** Configurar CORS adequadamente
4. **Opcional:** Melhorias de hash e rate limiting

Para um projeto comunitário de pequena escala, focar nas correções de criticidade Alta e Média é suficiente para garantir segurança adequada.

---

*Relatório gerado por análise automatizada de código.*
