"""Imagem de compartilhamento (Open Graph) por linha.

Até aqui **toda** página do site compartilhava a mesma imagem estática, então
um link de linha colado no WhatsApp saía com um card genérico. E o WhatsApp
não é detalhe: o ``ip_hash`` de maior volume do banco é o buscador de preview
dele — as pessoas já compartilham, só que sem nada visual que identifique a
linha.

Aqui o card é montado por linha, com o mesmo badge colorido do site. O
conteúdo é **estável** de propósito — nada de "próximo horário", que ficaria
errado no instante seguinte, porque o WhatsApp e o Facebook cacheiam a imagem
por muito tempo.

Função pura: recebe strings, devolve os bytes do PNG. Sem banco, sem rede.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Espelha o formato que o Open Graph espera (e que o WhatsApp recorta bem).
LARGURA, ALTURA = 1200, 630

_CREME = "#FBF4E4"
_TINTA = "#17130D"
_BRANCO = "#FFFFFF"
_CINZA = "#6B6357"

_FONTE = Path(__file__).parent.parent / "static" / "fonts" / "SpaceGrotesk.ttf"


def _fonte(tamanho: int, peso: str = "Bold") -> ImageFont.FreeTypeFont:
    """Space Grotesk no peso pedido. A variação é estado da instância, então
    cada tamanho/peso precisa da sua — não dá para reaproveitar uma só."""
    f = ImageFont.truetype(str(_FONTE), tamanho)
    try:
        f.set_variation_by_name(peso)
    except OSError:
        # FreeType sem suporte a fonte variável: segue no peso padrão em vez
        # de derrubar a geração do card.
        pass
    return f


def _encurtar(texto: str, fonte: ImageFont.FreeTypeFont, largura_max: int) -> str:
    """Corta com reticências quando o texto não cabe na largura dada."""
    if fonte.getlength(texto) <= largura_max:
        return texto
    while texto and fonte.getlength(texto + "…") > largura_max:
        texto = texto[:-1]
    return texto.rstrip() + "…"


@lru_cache(maxsize=64)
def gerar_card_rota(
    numero: str,
    nome: str,
    empresa: str,
    origem: str | None,
    destino: str | None,
    cor: str,
) -> bytes:
    """PNG 1200x630 do card de uma linha, pronto para ``og:image``.

    Cacheado em memória: o conteúdo só muda quando a linha muda de nome, e são
    poucas dezenas de linhas.
    """
    img = Image.new("RGB", (LARGURA, ALTURA), _CREME)
    d = ImageDraw.Draw(img)

    # Cartão branco com sombra sólida — a regra visual do neobrutalism do site:
    # borda grossa, sombra sem blur.
    m, sombra = 56, 14
    d.rectangle([m + sombra, m + sombra, LARGURA - m + sombra, ALTURA - m + sombra], fill=_TINTA)
    d.rectangle([m, m, LARGURA - m, ALTURA - m], fill=_BRANCO, outline=_TINTA, width=7)

    # Badge do número, na cor estável da linha.
    bx, by = m + 52, m + 62
    f_num = _fonte(104)
    largura_num = max(int(f_num.getlength(numero)), 60)
    bw, bh = largura_num + 64, 150
    d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=22, fill=cor, outline=_TINTA, width=6)
    d.text((bx + bw / 2, by + bh / 2), numero, font=f_num, fill=_BRANCO, anchor="mm")

    # Nome da linha, à direita do badge.
    tx = bx + bw + 44
    disponivel = LARGURA - m - 52 - tx
    f_nome = _fonte(60)
    d.text((tx, by + 16), _encurtar(nome, f_nome, disponivel), font=f_nome, fill=_TINTA)

    f_emp = _fonte(32, "Medium")
    d.text((tx, by + 96), _encurtar(empresa, f_emp, disponivel), font=f_emp, fill=_CINZA)

    # Trajeto, quando a linha tem origem e destino cadastrados.
    if origem and destino:
        f_traj = _fonte(40, "Medium")
        trajeto = f"{origem}  →  {destino}"
        d.text(
            (m + 52, by + bh + 74),
            _encurtar(trajeto, f_traj, LARGURA - 2 * m - 104),
            font=f_traj,
            fill=_TINTA,
        )

    # Rodapé: faixa de marca. As duas linhas são ancoradas pela base ("ls") para
    # o descendente do "g" de "região" não encostar na borda do cartão.
    f_sub = _fonte(28, "Medium")
    d.text(
        (m + 52, ALTURA - m - 46),
        "horários de ônibus da região",
        font=f_sub,
        fill=_CINZA,
        anchor="ls",
    )
    f_marca = _fonte(38)
    d.text((m + 52, ALTURA - m - 92), "usebusao.com", font=f_marca, fill=cor, anchor="ls")

    from io import BytesIO

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


if __name__ == "__main__":
    # Self-check mínimo: gera um card e confere que saiu PNG do tamanho certo.
    dados = ("100", "TREVO/CIDADE", "Viacao Del Rei", "TREVO", "CIDADE", "#6A4BD1")
    png = gerar_card_rota(*dados)
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "não saiu PNG"

    from io import BytesIO

    assert Image.open(BytesIO(png)).size == (LARGURA, ALTURA)
    # Segunda chamada tem que vir do cache, não regerar.
    assert gerar_card_rota(*dados) is png
    # Nome comprido não pode estourar nem quebrar.
    assert gerar_card_rota(
        "3825.A",
        "RESENDE COSTA / SÃO JOÃO DEL REI VIA COLINAS",
        "Viação Presidente",
        None,
        None,
        "#D6336C",
    )

    # Grava numa pasta temporária do sistema (não num caminho fixo) só para
    # dar para olhar o card depois de mexer no layout.
    import tempfile

    amostra = Path(tempfile.gettempdir()) / "og_exemplo.png"
    amostra.write_bytes(png)
    print(f"og_image: OK — exemplo em {amostra}")
