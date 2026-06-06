"""
Dependências compartilhadas do painel administrativo.

Contém funções de autenticação de sessão e autorização de API
usadas como dependências do FastAPI em todos os sub-módulos admin.
"""

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Cookie, HTTPException, Request
from fastapi.templating import Jinja2Templates

from app.utils.timeutils import utcnow

from ...config import get_settings

settings = get_settings()

# Prefixo obscuro do admin (deve bater com main.py)
ADMIN_PREFIX = "/adoado"

# Configuração de templates
import time as _time

app_path = Path(__file__).parent.parent.parent
templates = Jinja2Templates(directory=app_path / "templates")
templates.env.globals["cache_v"] = str(int(_time.time()))

# Armazenamento de sessões em memória (em produção, usar Redis ou banco)
_admin_sessions: dict[str, datetime] = {}

# Rate limiting de login: {ip: [timestamps]}
_login_attempts: dict[str, list[float]] = {}
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 900  # 15 minutos

# Remember-me: validade de 30 dias
REMEMBER_MAX_AGE_SECONDS = 30 * 24 * 3600


def check_login_rate_limit(ip: str) -> bool:
    """Verifica se o IP está bloqueado por rate limiting. Retorna True se permitido."""
    current_time = time.time()

    # Limpa tentativas antigas
    if ip in _login_attempts:
        _login_attempts[ip] = [
            t for t in _login_attempts[ip] if current_time - t < LOGIN_WINDOW_SECONDS
        ]

    # Verifica limite
    if ip in _login_attempts and len(_login_attempts[ip]) >= LOGIN_MAX_ATTEMPTS:
        return False

    return True


def record_login_attempt(ip: str):
    """Registra uma tentativa de login falhada."""
    if ip not in _login_attempts:
        _login_attempts[ip] = []
    _login_attempts[ip].append(time.time())


def clear_login_attempts(ip: str):
    """Limpa tentativas de login após login bem-sucedido."""
    if ip in _login_attempts:
        del _login_attempts[ip]


def create_session() -> str:
    """Cria uma nova sessão administrativa com validade de 24 horas."""
    token = secrets.token_urlsafe(32)
    _admin_sessions[token] = utcnow() + timedelta(hours=24)
    return token


def verify_session(token: str | None) -> bool:
    """Verifica se a sessão é válida e não expirou."""
    if not token or token not in _admin_sessions:
        return False
    if utcnow() > _admin_sessions[token]:
        del _admin_sessions[token]
        return False
    return True


def invalidate_session(token: str | None):
    """Invalida uma sessão administrativa existente."""
    if token and token in _admin_sessions:
        del _admin_sessions[token]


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
    if not hmac.compare_digest(signature, expected):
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
    if api_key and hmac.compare_digest(api_key, settings.admin_api_key):
        return True

    raise HTTPException(status_code=401, detail="Not authenticated")
