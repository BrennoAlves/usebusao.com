"""
Cache TTL em memória para funções assíncronas.

Fornece um decorator simples que armazena resultados de funções async
com tempo de expiração configurável, evitando chamadas repetidas ao banco.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import wraps
from typing import Any

from app.utils.timeutils import utcnow


class TTLCache:
    """
    Simple in-memory TTL cache for async functions.
    Strategy: Store (result, expiry_time) for each key.
    Key generation: Based on function name + stringified args.
    Max size is not enforced here, assumes low number of cached items for this use case.
    """

    def __init__(self, ttl_seconds: int = 300):
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[Any, datetime]] = {}

    @staticmethod
    def _eh_primitivo(valor: Any) -> bool:
        """Só tipos estáveis entram na chave do cache."""
        return isinstance(valor, str | int | float | bool | bytes | type(None))

    def __call__(self, func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Monta a chave ignorando argumentos não-primitivos (ex.: self, sessão
            # do banco). Sem isso, métodos recriados a cada request teriam um `self`
            # com endereço de memória diferente toda vez — o cache nunca daria hit
            # e o dicionário cresceria indefinidamente (vazamento de memória).
            key_args = tuple(a for a in args if self._eh_primitivo(a))
            key_kwargs = {k: v for k, v in kwargs.items() if self._eh_primitivo(v)}
            key = f"{func.__name__}:{key_args}:{key_kwargs}"

            now = utcnow()

            # Check cache
            if key in self._cache:
                result, expiry = self._cache[key]
                if now < expiry:
                    return result
                else:
                    # Expired
                    del self._cache[key]

            # Execute function
            result = await func(*args, **kwargs)

            # Store
            expiry = now + timedelta(seconds=self.ttl_seconds)
            self._cache[key] = (result, expiry)

            return result

        return wrapper


# Global instances for reuse
cache_1h = TTLCache(ttl_seconds=3600)
cache_5m = TTLCache(ttl_seconds=300)
