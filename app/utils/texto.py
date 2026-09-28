"""Normalização de texto compartilhada entre scrapers e serviços."""

import re
import unicodedata


def chave_canonica(nome: str | None) -> str:
    """Forma canônica de um nome de lugar, para comparar grafias diferentes.

    ``SÃO JOÃO DEL REI``, ``São João del-Rei`` e ``sao joao del rei`` colapsam
    todos em ``sao-joao-del-rei``: sem acento, minúsculo, e qualquer coisa que
    não seja letra ou número vira um hífen só.
    """
    if not nome:
        return ""
    texto = unicodedata.normalize("NFKD", nome.strip()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")
