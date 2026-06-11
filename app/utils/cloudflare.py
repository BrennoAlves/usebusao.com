"""Integração com a API da Cloudflare para limpeza de cache do edge."""

import logging

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


async def purgar_cache_cloudflare() -> None:
    """
    Limpa todo o cache da Cloudflare após mudanças de conteúdo.

    No-op se o token não estiver configurado. Falha silenciosa — nunca
    bloqueia a operação que disparou o purge; no pior caso o edge serve
    conteúdo antigo por até 5 minutos (TTL da Cache Rule).
    """
    settings = get_settings()
    if not settings.cloudflare_api_token or not settings.cloudflare_zone_id:
        return
    url = f"https://api.cloudflare.com/client/v4/zones/{settings.cloudflare_zone_id}/purge_cache"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resposta = await client.post(
                url,
                headers={"Authorization": f"Bearer {settings.cloudflare_api_token}"},
                json={"purge_everything": True},
            )
            if resposta.status_code != 200:
                logger.warning(f"Purge da Cloudflare retornou {resposta.status_code}")
    except Exception as e:
        logger.warning(f"Falha ao purgar cache da Cloudflare: {e}")
