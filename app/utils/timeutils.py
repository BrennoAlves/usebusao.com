"""Utilitários de data/hora."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

# Fuso da cidade. Os horários de ônibus no banco são hora local brasileira, e o
# painel agrega por dia local — nada disso pode depender do relógio do servidor.
TZ_SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def utcnow() -> datetime:
    """Horário atual em UTC, sem tzinfo (naive).

    Substitui datetime.utcnow() (deprecado no Python 3.12+) mantendo
    exatamente o mesmo comportamento: um datetime naive em UTC, compatível
    com as colunas DateTime naive do banco.
    """
    return datetime.now(UTC).replace(tzinfo=None)


def agora_sp() -> datetime:
    """Horário atual em São Paulo, com tzinfo."""
    return datetime.now(TZ_SAO_PAULO)
