"""Constantes compartilhadas do usebusao.com."""

from enum import IntEnum, StrEnum
from typing import Final


class DiaSemana(IntEnum):
    """Enum para dias da semana (0=Segunda, 6=Domingo)."""

    SEGUNDA = 0
    TERCA = 1
    QUARTA = 2
    QUINTA = 3
    SEXTA = 4
    SABADO = 5
    DOMINGO = 6


DIAS_SEMANA_NOMES: Final[dict[int, str]] = {
    DiaSemana.SEGUNDA: "Segunda-feira",
    DiaSemana.TERCA: "Terca-feira",
    DiaSemana.QUARTA: "Quarta-feira",
    DiaSemana.QUINTA: "Quinta-feira",
    DiaSemana.SEXTA: "Sexta-feira",
    DiaSemana.SABADO: "Sabado",
    DiaSemana.DOMINGO: "Domingo",
}

DIAS_SEMANA_MAP: Final[dict[str, int]] = {
    "segunda": 0,
    "seg": 0,
    "terca": 1,
    "ter": 1,
    "quarta": 2,
    "qua": 2,
    "quinta": 3,
    "qui": 3,
    "sexta": 4,
    "sex": 4,
    "sabado": 5,
    "sab": 5,
    "domingo": 6,
    "dom": 6,
}


def get_dia_nome(dia: int) -> str:
    """Retorna nome do dia em portugues."""
    return DIAS_SEMANA_NOMES.get(dia, "Desconhecido")


class LogStatus(StrEnum):
    """Status de execucao de logs."""

    SUCCESS = "success"
    ERROR = "error"
    WARNING = "warning"


class MudancaTipo(StrEnum):
    """Tipos de mudanca de horario."""

    ADICAO = "adicao"
    REMOCAO = "remocao"
    ALTERACAO = "alteracao"
    ALTERACAO_HORARIO = "alteracao_horario"


class Evento404Tipo(StrEnum):
    """Tipos de evento de engajamento da pagina 404 e do jogo 'Linha 404'."""

    VIEW = "view"  # humano abriu a pagina 404 (o JS do jogo executou)
    JOGO_INICIO = "jogo_inicio"  # interagiu com o jogo (primeira escolha)
    JOGO_FINAL = "jogo_final"  # alcancou um dos finais
