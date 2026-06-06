import httpx

from app.config import get_settings


async def notificar_cc(
    mensagem: str, projeto: str = "usebusao", imagem_url: str | None = None
) -> None:
    """Envia notificação para o cc. Falha silenciosa — nunca bloqueia o request."""
    settings = get_settings()
    if not settings.cc_notify_url or not settings.cc_notify_token:
        return
    payload = {"project": projeto, "message": mensagem}
    if imagem_url:
        payload["imagem_url"] = imagem_url
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            await client.post(
                settings.cc_notify_url,
                headers={"Authorization": f"Bearer {settings.cc_notify_token}"},
                json=payload,
            )
    except Exception:
        pass
