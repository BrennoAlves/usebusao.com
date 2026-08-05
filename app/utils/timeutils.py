"""Utilitários de data/hora."""

from datetime import UTC, date, datetime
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


def formatar_local(valor: date | datetime | None, formato: str = "%d/%m/%Y %H:%M") -> str:
    """Formata um instante gravado pelo banco no fuso da cidade.

    As colunas DateTime guardam UTC naive (ver ``utcnow``). Exibir o valor cru
    adianta tudo em 3h — foi o que fez um erro das 16:01 aparecer como 19:01 no
    painel e divergir do ``journalctl``, que já mostra hora local.

    ``date`` puro (data de evento, por exemplo) passa direto: não tem hora para
    converter. ``None`` vira string vazia, para o template decidir o fallback.
    """
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        em_utc = valor.replace(tzinfo=UTC) if valor.tzinfo is None else valor
        valor = em_utc.astimezone(TZ_SAO_PAULO)
    return valor.strftime(formato)
