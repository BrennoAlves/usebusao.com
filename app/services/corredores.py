"""Corredores origem↔destino: as linhas de todas as viações num quadro só.

A pergunta que o site não respondia era a mais buscada de todas: *"como vou de
São João del-Rei a Tiradentes de ônibus?"*. Esse trecho é servido por três
linhas de duas empresas, e cada uma vivia numa página separada que não conhecia
as outras — quem chegava numa delas não descobria que existiam mais duas.

Um corredor é o par **não-ordenado** de pontas: ida e volta são o mesmo
corredor, mostrado em dois sentidos. As pontas vêm de ``Rota.origem`` e
``Rota.destino``, que estão preenchidos em 100% das rotas ativas — mas com
grafias diferentes por scraper (``SÃO JOÃO DEL REI`` e ``São João Del Rei``
são a mesma cidade), então tudo passa por normalização antes de agrupar.

Funções puras: recebem rotas e horários já carregados, não tocam o banco.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

from .feriados import dia_efetivo
from .quadro_horarios import formatar_hora, nome_curto_sentido

# Conectores que ficam minúsculos no meio de um nome próprio (title case pt-BR).
_MINUSCULAS = {"de", "da", "do", "das", "dos", "del", "e", "di", "du"}

# Palavras que aparecem no nome de qualquer viação e não distinguem nenhuma.
_GENERICAS = {"viacao", "transporte", "transportes", "turismo", "ltda", "me", "eireli"}


def _chave(nome: str | None) -> str:
    """Forma canônica de uma ponta, para comparar grafias diferentes.

    ``SÃO JOÃO DEL REI``, ``São João Del Rei`` e ``sao joao del rei`` colapsam
    todos na mesma chave.
    """
    if not nome:
        return ""
    texto = unicodedata.normalize("NFKD", nome.strip()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")


def titulo(nome: str | None) -> str:
    """Nome de exibição: ``SÃO JOÃO DEL REI`` → ``São João del Rei``."""
    if not nome:
        return ""
    palavras = nome.strip().split()
    saida = []
    for i, w in enumerate(palavras):
        wl = w.lower()
        if "/" in wl:
            saida.append("/".join(s[:1].upper() + s[1:] for s in wl.split("/")))
        elif i > 0 and wl in _MINUSCULAS:
            saida.append(wl)
        else:
            saida.append(wl[:1].upper() + wl[1:])
    return " ".join(saida)


def nome_curto_empresa(nome: str | None) -> str:
    """Rótulo curto da viação: ``Viação Presidente`` → ``Presidente``.

    Aqui ninguém chama ônibus por número de linha — a referência de todo mundo
    é a viação. Como esse nome vai num rótulo de ~60px colado no chip de
    horário, as palavras genéricas ("Viação", "Transporte") saem e fica só o
    que identifica de fato. Se não sobrar nada, devolve o nome inteiro.
    """
    if not nome:
        return ""
    restantes = [w for w in nome.split() if _chave(w) not in _GENERICAS]
    return " ".join(restantes) if restantes else nome.strip()


@dataclass
class Corredor:
    """Um par de pontas e todas as linhas que ligam as duas."""

    slug: str
    ponta_a: str  # nome de exibição
    ponta_b: str
    chave_a: str
    chave_b: str
    rotas: list = field(default_factory=list)

    @property
    def nome(self) -> str:
        return f"{self.ponta_a} ↔ {self.ponta_b}"


def _slug_corredor(chave_1: str, chave_2: str) -> str:
    """Slug estável do par, independente da ordem em que as pontas chegaram."""
    return "-para-".join(sorted([chave_1, chave_2]))


def slug_do_corredor(origem: str | None, destino: str | None) -> str | None:
    """Slug do corredor de uma rota, ou ``None`` se ela não forma um par.

    Usado pela página da linha para linkar de volta ao trecho — o mesmo
    critério de ``agrupar_corredores``, para os dois nunca discordarem.
    """
    ka, kb = _chave(origem), _chave(destino)
    if not ka or not kb or ka == kb:
        return None
    return _slug_corredor(ka, kb)


def agrupar_corredores(rotas) -> dict[str, Corredor]:
    """Agrupa rotas ativas por par de pontas. Chave do dicionário é o slug.

    Rota sem origem ou sem destino é ignorada — sem as duas pontas não há
    corredor. Rota circular (origem == destino) também sai: o par degenera.
    """
    corredores: dict[str, Corredor] = {}
    for rota in rotas:
        ka, kb = _chave(rota.origem), _chave(rota.destino)
        if not ka or not kb or ka == kb:
            continue

        slug = _slug_corredor(ka, kb)
        if slug not in corredores:
            # A ponta "a" é sempre a de chave menor, para o título não depender
            # de qual rota foi vista primeiro.
            if ka <= kb:
                a_nome, b_nome, a_ch, b_ch = rota.origem, rota.destino, ka, kb
            else:
                a_nome, b_nome, a_ch, b_ch = rota.destino, rota.origem, kb, ka
            corredores[slug] = Corredor(
                slug=slug,
                ponta_a=titulo(a_nome),
                ponta_b=titulo(b_nome),
                chave_a=a_ch,
                chave_b=b_ch,
            )
        corredores[slug].rotas.append(rota)
    return corredores


def _sentido_da_saida(rota, observacao: str | None, chave_a: str) -> str:
    """``"ab"`` se esta saída vai da ponta A para a B, ``"ba"`` no contrário.

    O sentido está em ``Horario.observacao`` ("Saída de X"). Quando o scraper
    não soube a cidade e gravou um nome genérico, cai para a origem da rota.
    """
    de_onde = nome_curto_sentido(observacao) if observacao else ""
    chave_saida = _chave(de_onde)
    if chave_saida in (chave_a,):
        return "ab"
    if chave_saida:
        return "ba"
    # Sem sentido legível: assume que a primeira direção sai da origem da rota.
    return "ab" if _chave(rota.origem) == chave_a else "ba"


def montar_corredor(corredor: Corredor, horarios_por_rota: dict[int, list], agora: datetime):
    """Quadro unificado do corredor: as saídas das duas pontas, de todas as linhas.

    Devolve ``{"ab": [...], "ba": [...]}`` onde cada item é uma saída do dia de
    hoje, já ordenada por hora e marcada com a linha e a empresa que a opera —
    é isso que faz a página valer mais que as páginas de rota separadas.
    """
    dia = dia_efetivo(agora.date())
    agora_hhmm = agora.strftime("%H:%M")

    saidas: dict[str, list[dict]] = {"ab": [], "ba": []}
    for rota in corredor.rotas:
        for h in horarios_por_rota.get(rota.id, []):
            if h.dia_semana != dia:
                continue
            sentido = _sentido_da_saida(rota, h.observacao, corredor.chave_a)
            hora = formatar_hora(h.hora)
            saidas[sentido].append(
                {
                    "hora": hora,
                    "rota_numero": rota.numero,
                    "rota_slug": rota.slug,
                    "empresa": rota.empresa.nome if rota.empresa else "",
                    "empresa_curta": nome_curto_empresa(rota.empresa.nome if rota.empresa else ""),
                    "passou": hora < agora_hhmm,
                    "nota": h.nota,
                }
            )

    for lista in saidas.values():
        # Ordena por hora; empate desempata pelo número da linha para a ordem
        # não variar entre requisições.
        lista.sort(key=lambda s: (s["hora"], s["rota_numero"]))
    return saidas


if __name__ == "__main__":
    # Self-check mínimo (ponytail: uma checagem executável para lógica não-trivial).
    from datetime import time as _t
    from types import SimpleNamespace as _NS

    def _rota(id_, numero, origem, destino, empresa):
        return _NS(
            id=id_,
            numero=numero,
            nome=f"{origem} x {destino}",
            slug=f"{numero}-slug",
            origem=origem,
            destino=destino,
            empresa=_NS(nome=empresa),
        )

    # A mesma cidade escrita de três jeitos tem que cair no mesmo corredor.
    rotas = [
        _rota(1, "3517", "SÃO JOÃO DEL REI", "TIRADENTES", "Viação Presidente"),
        _rota(2, "101", "São João Del Rei", "Tiradentes", "Viacao Edilson"),
        _rota(3, "100", "Tiradentes", "São João Del Rei", "Viacao Edilson"),
        _rota(4, "999", "TIJUCO", "BENGO", "DKN Transporte"),
    ]

    # O rótulo do chip é a viação, então o encurtamento é o que o passageiro lê.
    assert nome_curto_empresa("Viação Presidente") == "Presidente"
    assert nome_curto_empresa("Viacao Del Rei") == "Del Rei"
    assert nome_curto_empresa("DKN Transporte") == "DKN"
    assert nome_curto_empresa("Viação") == "Viação", "sem sobra, mantém o nome inteiro"
    assert nome_curto_empresa(None) == ""
    grupos = agrupar_corredores(rotas)
    assert len(grupos) == 2, grupos.keys()
    corr = grupos["sao-joao-del-rei-para-tiradentes"]
    assert len(corr.rotas) == 3, "ida e volta são o mesmo corredor"
    assert corr.ponta_a == "São João del Rei" and corr.ponta_b == "Tiradentes", corr.nome

    # Rota circular e rota sem ponta não viram corredor.
    assert agrupar_corredores([_rota(5, "1", "X", "X", "E")]) == {}
    assert agrupar_corredores([_rota(6, "1", None, "Y", "E")]) == {}

    def _h(dia, hora, obs):
        return _NS(dia_semana=dia, hora=_t.fromisoformat(hora), observacao=obs, nota=None)

    # Quarta-feira 22/07/2026, 08:00.
    agora = datetime(2026, 7, 22, 8, 0)
    por_rota = {
        1: [_h(2, "07:00", "Saída de SÃO JOÃO DEL REI"), _h(2, "09:00", "Saída de TIRADENTES")],
        2: [_h(2, "08:30", "Saída de São João Del Rei")],
        3: [_h(2, "10:00", "Saída de Tiradentes")],
    }
    quadro = montar_corredor(corr, por_rota, agora)
    assert [s["hora"] for s in quadro["ab"]] == ["07:00", "08:30"], quadro["ab"]
    assert [s["hora"] for s in quadro["ba"]] == ["09:00", "10:00"], quadro["ba"]
    # As duas empresas aparecem misturadas no mesmo sentido — o ponto da página.
    assert {s["empresa_curta"] for s in quadro["ab"]} == {"Presidente", "Edilson"}
    assert quadro["ab"][0]["passou"] is True and quadro["ab"][1]["passou"] is False

    print("corredores: OK")
