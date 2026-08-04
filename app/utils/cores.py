"""Cor do badge de linha — compartilhada entre o site, o JS e a imagem OG.

A cor é atribuída por **número de linha** (hash estável), não por viação: a
mesma linha tem sempre a mesma cor em qualquer lugar que apareça. Estas cores
são espelhadas em ``corLinha()`` no JS; mudar aqui exige mudar lá.

Mora em ``utils`` e não no router porque a geração da imagem OG
(``services.og_image``) também precisa dela, e service não importa de router.
"""

from __future__ import annotations

# Cores fortes com texto branco (contraste AA). Sem marrom.
LINE_COLORS = ["#D6336C", "#6A4BD1", "#00805B", "#1971C2", "#E03131", "#0B7285"]


def cor_linha(numero: str | None) -> str:
    """Retorna uma cor estável para o badge da linha a partir do número."""
    if not numero:
        return LINE_COLORS[0]
    idx = sum(ord(c) for c in str(numero)) % len(LINE_COLORS)
    return LINE_COLORS[idx]
