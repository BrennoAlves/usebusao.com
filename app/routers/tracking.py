"""
Coleta de eventos de engajamento da pagina 404 e do jogo "Linha 404".

O beacon do jogo (static/js/404-game.js) envia eventos para ca: view da pagina,
inicio do jogo e finais alcancados. Como o jogo so roda via JavaScript, bots
nao geram esses eventos — a contagem reflete humanos reais.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..schemas.evento404 import Evento404Request
from ..services.estatisticas import EstatisticasService

router = APIRouter()


@router.post("/404/evento", status_code=204)
async def registrar_evento_404(
    payload: Evento404Request,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Registra um evento do jogo da 404.

    Sempre responde 204 (o beacon nao le o corpo). Eventos invalidos sao
    descartados silenciosamente no service, sem revelar a deteccao.
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    estatisticas = EstatisticasService(db)
    await estatisticas.registrar_evento_404(
        tipo=payload.tipo,
        final_id=payload.final_id,
        ip=client_ip,
        user_agent=user_agent,
    )
    return Response(status_code=204)
