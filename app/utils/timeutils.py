"""Utilitários de data/hora."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Horário atual em UTC, sem tzinfo (naive).

    Substitui datetime.utcnow() (deprecado no Python 3.12+) mantendo
    exatamente o mesmo comportamento: um datetime naive em UTC, compatível
    com as colunas DateTime naive do banco.
    """
    return datetime.now(UTC).replace(tzinfo=None)
