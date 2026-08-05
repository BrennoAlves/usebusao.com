"""
Dependências compartilhadas do painel administrativo.

Contém funções de autenticação de sessão e autorização de API
usadas como dependências do FastAPI em todos os sub-módulos admin.
"""

import hashlib
import hmac
import secrets
import time
from pathlib import Path

from fastapi import Cookie, HTTPException, Request
from fastapi.templating import Jinja2Templates

from app.utils import state_store

from ...config import get_settings
from ...services.envio_publico import PoliticaEnvio

settings = get_settings()

# Prefixo obscuro do admin (deve bater com main.py)
ADMIN_PREFIX = "/adoado"

# Configuração de templates
import time as _time

from ...utils.estatico import estatico_existe, filtrar_estaticos
from ...utils.timeutils import formatar_local

app_path = Path(__file__).parent.parent.parent
templates = Jinja2Templates(directory=app_path / "templates")
templates.env.globals["cache_v"] = str(int(_time.time()))
templates.env.globals["estatico_existe"] = estatico_existe
templates.env.globals["filtrar_estaticos"] = filtrar_estaticos

# Datas do banco são UTC naive; exibir sem passar por aqui adianta tudo em 3h.
templates.env.filters["hora_local"] = formatar_local

# Sessões e rate-limits ficam num SQLite leve (state_store) para sobreviver a
# restart sem depender de Redis. Ver app/utils/state_store.py.
SESSION_MAX_AGE_SECONDS = 24 * 3600

# Remember-me: validade de 7 dias (janela curta reduz risco se o cookie vazar)
REMEMBER_MAX_AGE_SECONDS = 7 * 24 * 3600

# O login usa o mesmo caminho de rate-limit dos formulários públicos, mas nenhuma
# camada anti-spam: aqui a "tentativa" é contada na FALHA (não no sucesso), e um
# login certo zera a janela. 5 tentativas / 15 minutos por IP, como sempre foi.
POLITICA_LOGIN = PoliticaEnvio(escopo="login", limite=5, janela=900)


def create_session() -> str:
    """Cria uma nova sessão administrativa com validade de 24 horas."""
    token = secrets.token_urlsafe(32)
    state_store.session_set(token, time.time() + SESSION_MAX_AGE_SECONDS)
    return token


def verify_session(token: str | None) -> bool:
    """Verifica se a sessão é válida e não expirou."""
    return bool(token) and state_store.session_is_valid(token)


def invalidate_session(token: str | None):
    """Invalida uma sessão administrativa existente."""
    if token:
        state_store.session_delete(token)


# --- Remember-me (cookie assinado stateless) ---


def create_remember_token() -> str:
    """Cria um token remember-me assinado com HMAC.

    Formato: {expiry_timestamp}.{hmac_sha256(expiry_timestamp, admin_api_key)}
    Stateless — não precisa de armazenamento no servidor.
    """
    expiry = str(int(time.time()) + REMEMBER_MAX_AGE_SECONDS)
    signature = hmac.new(
        settings.admin_api_key.encode(), expiry.encode(), hashlib.sha256
    ).hexdigest()
    return f"{expiry}.{signature}"


def verify_remember_token(token: str | None) -> bool:
    """Valida token remember-me: HMAC correto e não expirado."""
    if not token or "." not in token:
        return False

    parts = token.split(".", 1)
    if len(parts) != 2:
        return False

    expiry_str, signature = parts
    try:
        expiry = int(expiry_str)
    except ValueError:
        return False

    # Verifica HMAC
    expected = hmac.new(
        settings.admin_api_key.encode(), expiry_str.encode(), hashlib.sha256
    ).hexdigest()
    # .encode(): a assinatura vem do cookie, então pode ter byte não-ASCII
    # e compare_digest com str levantaria TypeError.
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        return False

    # Verifica expiração
    if time.time() > expiry:
        return False

    return True


async def get_admin_session(
    request: Request,
    admin_token: str | None = Cookie(None),
    admin_remember: str | None = Cookie(None),
):
    """Dependência do FastAPI para verificar sessão admin.

    Se a sessão expirou mas existe um remember-me válido,
    cria uma nova sessão automaticamente.
    """
    # Sessão ativa → OK
    if verify_session(admin_token):
        return True

    # Sem remember-me → rejeita
    if not verify_remember_token(admin_remember):
        raise HTTPException(status_code=401, detail="Not authenticated")

    # Remember-me válido → cria nova sessão e seta cookie na resposta
    new_token = create_session()
    request.state.new_admin_token = new_token
    return True


async def require_api_auth(
    request: Request,
    admin_token: str | None = Cookie(None),
    admin_remember: str | None = Cookie(None),
):
    """
    Dependência para operações de escrita da API.

    Aceita autenticação por:
    - Cookie de sessão admin (para o dashboard no navegador)
    - Cookie remember-me (restaura sessão automaticamente)
    - Header X-API-Key (para acesso programático)
    """
    # Verifica cookie de sessão primeiro
    if verify_session(admin_token):
        return True

    # Verifica remember-me
    if verify_remember_token(admin_remember):
        new_token = create_session()
        request.state.new_admin_token = new_token
        return True

    # Verifica header X-API-Key
    api_key = request.headers.get("X-API-Key")
    if api_key and hmac.compare_digest(api_key.encode(), settings.admin_api_key.encode()):
        return True

    raise HTTPException(status_code=401, detail="Not authenticated")
