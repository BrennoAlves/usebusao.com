"""
Cache TTL em memória para funções assíncronas.

Fornece um decorator simples que armazena resultados de funções async
com tempo de expiração configurável, evitando chamadas repetidas ao banco.
"""
import asyncio
from datetime import datetime, timedelta
from typing import Any, Callable
from functools import wraps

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

    def __call__(self, func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Create a simple key (not robust for complex objects, but fine for basic types)
            key = f"{func.__name__}:{str(args)}:{str(kwargs)}"
            
            now = datetime.utcnow()
            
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
