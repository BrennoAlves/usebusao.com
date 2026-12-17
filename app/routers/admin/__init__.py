"""
Pacote do painel administrativo do usebusao.com.

Monta o router principal incluindo todos os sub-módulos:
- auth: login, logout, sessões
- dashboard: dashboard principal e problemas
- acoes: toggle empresa/rota, scraping, logs
- horarios: editor de horários, import/export, Gemini AI
- eventos: horários especiais para eventos (Carnaval, Natal, etc.)
"""

from fastapi import APIRouter

from .acoes import router as acoes_router
from .adocao import router as adocao_router
from .auth import router as auth_router
from .cartaz import router as cartaz_router
from .dashboard import router as dashboard_router
from .erros import router as erros_router
from .eventos import router as eventos_router
from .horarios import router as horarios_router
from .logs import router as logs_router
from .mudancas import router as mudancas_router
from .recados import router as recados_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(dashboard_router)
router.include_router(acoes_router)
router.include_router(horarios_router)
router.include_router(cartaz_router)
router.include_router(recados_router)
router.include_router(logs_router)
router.include_router(eventos_router)
router.include_router(mudancas_router)
router.include_router(adocao_router)
router.include_router(erros_router)
