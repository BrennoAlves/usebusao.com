"""Calendário de feriados: qual grade de horário vale hoje.

O quadro de horários tem três baldes — ``uteis``, ``sabado``, ``domingo`` — e o
balde ``domingo`` é rotulado "Dom/Fer" no site inteiro. A grade do feriado
**já existe** no banco desde sempre; o que faltava era o app saber que hoje é
feriado. Sem isso, numa terça-feira feriado o site abria a aba Seg–Sex e
calculava o "próximo sai às" pela grade errada, mandando a pessoa ao ponto
esperar um ônibus que não vem.

Os feriados **nacionais** são determinísticos e ficam aqui: os de data fixa
mais os móveis derivados da Páscoa. Os **municipais** não ficam — chutar data
de feriado municipal reintroduziria exatamente o bug que este módulo conserta.
Eles entram por configuração (``FERIADOS_EXTRA`` no ``.env``), sem deploy.

Funções puras: sem banco, sem rede, sem relógio implícito.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

from ..config import get_settings

# Feriados nacionais de data fixa (mês, dia). Consciência Negra (20/11) é
# nacional desde a Lei 14.759/2023.
_FIXOS: dict[tuple[int, int], str] = {
    (1, 1): "Confraternização Universal",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalho",
    (9, 7): "Independência",
    (10, 12): "Nossa Senhora Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamação da República",
    (11, 20): "Consciência Negra",
    (12, 25): "Natal",
}

# Feriados móveis, em dias de deslocamento a partir do domingo de Páscoa.
# Carnaval e Corpus Christi são ponto facultativo na lei federal, mas na prática
# o ônibus roda grade de domingo — e em São João del-Rei o Carnaval é o maior
# evento do ano. Quando a viação publica um quadro específico para a data, o
# ``EventoEspecial`` do admin tem precedência e mostra o quadro dele por cima.
_MOVEIS: dict[int, str] = {
    -48: "Segunda de Carnaval",
    -47: "Carnaval",
    -2: "Sexta-feira Santa",
    60: "Corpus Christi",
}


def domingo_de_pascoa(ano: int) -> date:
    """Domingo de Páscoa do ano (algoritmo gregoriano anônimo / Meeus)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    lu = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lu) // 451
    mes, dia = divmod(h + lu - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


@lru_cache(maxsize=8)
def _nacionais(ano: int) -> dict[date, str]:
    """Todos os feriados nacionais do ano, fixos e móveis."""
    feriados = {date(ano, mes, dia): nome for (mes, dia), nome in _FIXOS.items()}
    pascoa = domingo_de_pascoa(ano)
    for desloc, nome in _MOVEIS.items():
        feriados[pascoa + timedelta(days=desloc)] = nome
    return feriados


@lru_cache(maxsize=1)
def _extras() -> tuple[dict[date, str], dict[tuple[int, int], str]]:
    """Feriados municipais vindos do ``.env`` (``FERIADOS_EXTRA``).

    Dois formatos, ambos com nome opcional depois de ``=``:

    * ``MM-DD`` — data fixa que **repete todo ano** (``06-14=Nhá Chica``). É o
      caso da maioria dos feriados municipais, e evita ter que reconfigurar a
      lista em janeiro de cada ano.
    * ``AAAA-MM-DD`` — data única, para o ano indicado só.

    Entrada inválida é ignorada em silêncio: configuração torta não pode
    derrubar o site.
    """
    unicos: dict[date, str] = {}
    anuais: dict[tuple[int, int], str] = {}
    for item in get_settings().feriados_extra:
        texto, _, nome = item.partition("=")
        texto = texto.strip()
        rotulo = nome.strip() or "Feriado municipal"
        partes = texto.split("-")
        try:
            if len(partes) == 2:
                mes, dia = int(partes[0]), int(partes[1])
                # Ano bissexto na validação para 29/02 ser aceito.
                date(2024, mes, dia)
                anuais[(mes, dia)] = rotulo
            else:
                unicos[date.fromisoformat(texto)] = rotulo
        except ValueError:
            continue
    return unicos, anuais


def nome_feriado(data: date) -> str | None:
    """Nome do feriado nessa data, ou ``None`` se for dia comum."""
    unicos, anuais = _extras()
    return unicos.get(data) or anuais.get((data.month, data.day)) or _nacionais(data.year).get(data)


def eh_feriado(data: date) -> bool:
    """A data é feriado (nacional ou municipal configurado)?"""
    return nome_feriado(data) is not None


def dia_efetivo(data: date) -> int:
    """Índice de dia da semana que a **grade** deve usar nessa data.

    Devolve 6 (domingo) em feriado, senão o dia real. É o único ponto de
    tradução entre "que dia é hoje no calendário" e "que coluna do quadro
    vale hoje" — quem precisa do dia real para rótulo usa ``data.weekday()``.
    """
    return 6 if eh_feriado(data) else data.weekday()


if __name__ == "__main__":
    # Self-check mínimo (ponytail: uma checagem executável para lógica não-trivial).
    assert domingo_de_pascoa(2024) == date(2024, 3, 31), domingo_de_pascoa(2024)
    assert domingo_de_pascoa(2025) == date(2025, 4, 20), domingo_de_pascoa(2025)
    assert domingo_de_pascoa(2026) == date(2026, 4, 5), domingo_de_pascoa(2026)

    # Sexta-feira Santa de 2026 = 3 de abril; Corpus Christi = 4 de junho.
    assert nome_feriado(date(2026, 4, 3)) == "Sexta-feira Santa"
    assert nome_feriado(date(2026, 6, 4)) == "Corpus Christi"

    # 7 de setembro de 2026 cai numa segunda: a grade tem que virar domingo.
    sete_set = date(2026, 9, 7)
    assert sete_set.weekday() == 0, "premissa do teste: é segunda-feira"
    assert dia_efetivo(sete_set) == 6
    assert nome_feriado(sete_set) == "Independência"

    # Municipais de SJDR (Decreto 12.311/2025), configurados como data anual:
    # valem em qualquer ano, sem reconfigurar em janeiro.
    for ano in (2026, 2027, 2031):
        assert nome_feriado(date(ano, 6, 14)) == "Dia de Nhá Chica", ano
        assert nome_feriado(date(ano, 8, 15)) == "Assunção de Nossa Senhora", ano
        assert nome_feriado(date(ano, 12, 8)) == "Aniversário da cidade", ano

    # Dia comum continua sendo ele mesmo.
    assert dia_efetivo(date(2026, 9, 8)) == 1
    assert nome_feriado(date(2026, 9, 8)) is None

    print("feriados: OK")
