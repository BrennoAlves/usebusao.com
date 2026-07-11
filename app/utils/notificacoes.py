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
            resp = await client.post(
                settings.cc_notify_url,
                headers={"Authorization": f"Bearer {settings.cc_notify_token}"},
                json=payload,
            )
        resp.raise_for_status()
    except Exception as exc:
        # Falha silenciosa para o request, mas registrada para correção proativa:
        # se a notificação cai, o dono deixa de saber de contatos/reportes.
        from .erro_log import registrar_erro

        await registrar_erro(
            "notificar_cc",
            "Falha ao enviar notificação para o gateway cc",
            detalhes=f"projeto={projeto} · erro={type(exc).__name__}: {exc}",
        )
