"""
Configuração da aplicação usebusao.com.

Define todas as configurações via variáveis de ambiente usando Pydantic Settings,
incluindo banco de dados, API, rate limiting, scraping, logging e acesso admin.
"""

import json
import logging
import sys
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.utils.timeutils import utcnow


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "usebusao.com"
    app_version: str = "1.0.0"
    debug: bool = False

    # Database
    database_url: str = "sqlite+aiosqlite:///./usebusao.db"

    # API
    api_prefix: str = "/api"
    cors_origins: list[str] = ["http://localhost:3000"]  # Restrictive default
    # Hosts aceitos no header Host (TrustedHostMiddleware). Inclui localhost e
    # testserver para health checks internos e a suíte de testes.
    allowed_hosts: list[str] = [
        "usebusao.com",
        "*.usebusao.com",
        "localhost",
        "127.0.0.1",
        "testserver",
        "test",
    ]

    # Rate limiting
    rate_limit_requests: int = 100
    rate_limit_window: int = 60  # seconds

    # Scraping
    scraper_timeout: int = 30  # seconds
    scraper_retry_attempts: int = 3
    scraper_user_agent: str = "usebusao/1.0 (+https://usebusao.com)"

    # Scheduler
    scheduler_enabled: bool = True
    scraping_cron_day: str = "*"  # Every day
    scraping_cron_hour: int = 2
    scraping_cron_minute: int = 0

    # Gemini AI
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_enabled: bool = True

    # Admin
    admin_api_key: str = "change-me-in-production"

    # Segurança
    trusted_proxy_ips: list[str] = [
        "127.0.0.1"
    ]  # IPs confiáveis para proxy headers (ex: Nginx local)
    max_xlsx_rows: int = 500  # Limite de linhas por aba em uploads XLSX
    pdf_parse_timeout: int = 30  # Timeout em segundos para parsing de PDF

    # Estado persistido (sessões admin + rate-limits) — SQLite dedicado
    state_db_path: str = "usebusao_state.db"

    # Feriados municipais. Os nacionais são calculados em services/feriados.py;
    # os municipais mudam de cidade para cidade e por isso ficam em configuração,
    # nunca no código. Em feriado o site mostra a grade de domingo.
    #
    # Formato: "MM-DD" repete todo ano, "AAAA-MM-DD" vale só naquele ano; o
    # nome depois do "=" é opcional.
    #
    # O padrão são os feriados municipais de São João del-Rei (Decreto
    # Municipal nº 12.311, de 18/12/2025). Corpus Christi também é feriado
    # municipal aqui, mas já sai calculado a partir da Páscoa.
    feriados_extra: list[str] = [
        "06-14=Dia de Nhá Chica",
        "08-15=Assunção de Nossa Senhora",
        "12-08=Aniversário da cidade",
    ]

    # Privacy
    ip_hash_salt: str = ""

    # Keep-alive
    keep_alive_interval: int = 600  # 10 minutes in seconds

    # cc — gateway de notificações
    cc_notify_url: str = ""
    cc_notify_token: str = ""
    site_base_url: str = "https://usebusao.com"

    # Cloudflare — purge de cache do edge após mudanças de conteúdo
    cloudflare_api_token: str = ""
    cloudflare_zone_id: str = ""

    # Cloudflare Turnstile — anti-bot dos formulários públicos (adoção/contato).
    # Sem secret configurado, a verificação Turnstile é pulada (dev/testes); em
    # produção, DEFINA ambos para a proteção ficar ativa.
    turnstile_site_key: str = ""  # chave pública (vai no HTML)
    turnstile_secret_key: str = ""  # secret (validação server-side; NUNCA no front)


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


class JSONFormatter(logging.Formatter):
    """Custom JSON formatter for structured logging."""

    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": utcnow().isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Add extra context if available
        if hasattr(record, "empresa_id"):
            log_data["empresa_id"] = record.empresa_id
        if hasattr(record, "rota_id"):
            log_data["rota_id"] = record.rota_id
        if hasattr(record, "operation"):
            log_data["operation"] = record.operation
        if hasattr(record, "extra_data"):
            log_data["extra"] = record.extra_data

        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_data, ensure_ascii=False)


def setup_logging(debug: bool = False) -> logging.Logger:
    """Configure structured logging for the application."""

    logger = logging.getLogger("usebusao")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)

    # Remove existing handlers
    logger.handlers.clear()

    # Console handler with JSON formatting
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG if debug else logging.INFO)

    if debug:
        # Use simple format for development
        formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    else:
        # Use JSON format for production
        formatter = JSONFormatter()

    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger


def get_logger() -> logging.Logger:
    """Get the application logger."""
    return logging.getLogger("usebusao")


class LoggerAdapter(logging.LoggerAdapter):
    """Logger adapter with context support."""

    def process(self, msg, kwargs):
        extra = kwargs.get("extra", {})
        extra.update(self.extra)
        kwargs["extra"] = extra
        return msg, kwargs


def get_context_logger(
    empresa_id: int | None = None, rota_id: int | None = None, operation: str | None = None
) -> LoggerAdapter:
    """Get a logger with context information."""
    from typing import Any

    extra: dict[str, Any] = {}
    if empresa_id is not None:
        extra["empresa_id"] = empresa_id
    if rota_id is not None:
        extra["rota_id"] = rota_id
    if operation is not None:
        extra["operation"] = operation

    return LoggerAdapter(get_logger(), extra)
