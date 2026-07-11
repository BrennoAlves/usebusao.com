"""Registro de erros/falhas silenciosas da aplicação.

``registrar_erro`` é seguro por construção: abre a própria sessão (não interfere
na transação do request) e nunca levanta exceção — se o próprio registro falhar,
apenas loga no stdout. Assim pode ser chamado de qualquer ponto que hoje engole
um erro em silêncio, sem risco de derrubar o fluxo original.
"""

import logging

from sqlalchemy import select

from ..database import AsyncSessionLocal
from ..models.erro_app import ErroApp
from .timeutils import utcnow


async def registrar_erro(contexto: str, mensagem: str, detalhes: str | None = None) -> None:
    """Registra (ou agrega) um erro da aplicação no log visível no admin.

    Agrupa por (contexto, mensagem) enquanto não resolvido: repetições só
    incrementam o contador. Mantenha ``mensagem`` estável (sem IP/valores
    variáveis) — dados do caso específico vão em ``detalhes``.
    """
    novo = False
    try:
        async with AsyncSessionLocal() as session:
            existente = (
                await session.execute(
                    select(ErroApp)
                    .where(
                        ErroApp.contexto == contexto,
                        ErroApp.mensagem == mensagem,
                        ErroApp.resolvido.is_(False),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()

            if existente is not None:
                existente.ocorrencias += 1
                existente.ultima_em = utcnow()
                if detalhes:
                    existente.detalhes = detalhes
            else:
                session.add(ErroApp(contexto=contexto, mensagem=mensagem, detalhes=detalhes))
                novo = True

            await session.commit()
    except Exception:
        # Nunca propaga: o log de erro não pode ser fonte de novos erros.
        logging.getLogger("usebusao").exception("Falha ao registrar erro da aplicação")
        return

    # Alerta na cc só quando o erro é NOVO (primeira ocorrência do grupo em
    # aberto) — repetições só somam no painel, sem encher seu telefone. Nunca
    # alerta sobre a própria cc (evita loop quando o gateway está fora).
    if novo and contexto != "notificar_cc":
        try:
            from .notificacoes import notificar_cc

            corpo = f"⚠️ Novo erro no usebusao\n\n[{contexto}] {mensagem}"
            if detalhes:
                corpo += f"\n\n{detalhes}"
            await notificar_cc(corpo)
        except Exception:
            logging.getLogger("usebusao").exception("Falha ao alertar erro na cc")
