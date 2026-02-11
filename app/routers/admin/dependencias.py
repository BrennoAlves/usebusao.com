"""
Dependências compartilhadas do painel administrativo.

Contém funções de autenticação de sessão e autorização de API
usadas como dependências do FastAPI em todos os sub-módulos admin.
"""
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Cookie, HTTPException, Request
from fastapi.templating import Jinja2Templates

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


def check_login_rate_limit(ip: str) -> bool:
    """Verifica se o IP está bloqueado por rate limiting. Retorna True se permitido."""
    current_time = time.time()

    # Limpa tentativas antigas
    if ip in _login_attempts:
        _login_attempts[ip] = [
            t for t in _login_attempts[ip]
            if current_time - t < LOGIN_WINDOW_SECONDS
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
    _admin_sessions[token] = datetime.utcnow() + timedelta(hours=24)
    return token


def verify_session(token: str | None) -> bool:
    """Verifica se a sessão é válida e não expirou."""
    if not token or token not in _admin_sessions:
        return False
    if datetime.utcnow() > _admin_sessions[token]:
        del _admin_sessions[token]
        return False
    return True


def invalidate_session(token: str | None):
    """Invalida uma sessão administrativa existente."""
    if token and token in _admin_sessions:
        del _admin_sessions[token]


async def get_admin_session(admin_token: str | None = Cookie(None)):
    """Dependência do FastAPI para verificar sessão admin."""
    if not verify_session(admin_token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return True


async def require_api_auth(
    request: Request,
    admin_token: str | None = Cookie(None)
):
    """
    Dependência para operações de escrita da API.

    Aceita autenticação por:
    - Cookie de sessão admin (para o dashboard no navegador)
    - Header X-API-Key (para acesso programático)
    """
    # Verifica cookie de sessão primeiro
    if verify_session(admin_token):
        return True

    # Verifica header X-API-Key
    api_key = request.headers.get("X-API-Key")
    if api_key and api_key == settings.admin_api_key:
        return True

    raise HTTPException(status_code=401, detail="Not authenticated")
