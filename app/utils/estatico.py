"""Checagem de existência de arquivo servido em ``/static``.

Existe porque um caminho guardado no banco (``Recado.imagem_path``, as fotos de
``animais_adocao``) pode apontar para arquivo que não está mais no disco — a
rotação de uploads apaga o arquivo e não mexe na coluna. Sem esta checagem o
template emite um ``<img>`` que o navegador não consegue carregar, e o painel
mostra o ícone de imagem quebrada.

Não nulificamos a coluna de propósito: restaurar a pasta a partir do backup faz
as imagens voltarem sozinhas, o que não aconteceria se o caminho tivesse sido
apagado do banco.
"""

from pathlib import Path

_STATIC_DIR = Path(__file__).parent.parent / "static"


def estatico_existe(caminho: str | None) -> bool:
    """True se ``caminho`` (relativo a ``app/static/``) existe no disco.

    Caminho vazio, absoluto ou com ``..`` devolve False — nunca sai de
    ``app/static/``, mesmo que o valor no banco esteja corrompido.
    """
    if not caminho or not isinstance(caminho, str):
        return False
    alvo = (_STATIC_DIR / caminho).resolve()
    if not alvo.is_relative_to(_STATIC_DIR.resolve()):
        return False
    return alvo.is_file()


def filtrar_estaticos(caminhos) -> list[str]:
    """Mantém só os caminhos que existem no disco.

    Para listas de fotos (adoção), onde o template conta ``| length`` para decidir
    entre carrossel e foto única — guardar cada ``<img>`` deixaria a contagem
    mentindo.
    """
    if not caminhos:
        return []
    return [c for c in caminhos if estatico_existe(c)]
