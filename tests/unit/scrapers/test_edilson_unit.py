"""Testes do EdilsonScraper exercitado pela interface real do orquestrador.

O scraper roda de verdade (`scrape_all` → `parse_rotas` → `parse_horarios`);
só o `fetch_page` é substituído por HTML fixo, então nenhum browser sobe.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app.models import Horario, Rota
from app.scrapers.edilson import EdilsonScraper
from app.services.scraper_service import scrape_empresas
from tests.factories import fake_processar_observacoes, make_empresa

# Uma aba por direção, cobrindo os três formatos de tabela que o scraper trata:
# colunas por dia, "Horário/Observação" e o layout próprio de Santa Cruz.
HTML = """
<div class="tabs">
  <button class="tab-btn" data-target="tir-sj">Tiradentes x SJDR</button>
  <button class="tab-btn" data-target="sj-tir">SJDR x Tiradentes</button>
  <button class="tab-btn" data-target="scz">Santa Cruz</button>
</div>

<div id="tir-sj">
  <table>
    <thead>
      <tr><th>Segunda a Sexta</th><th>Sábado</th><th>Domingo</th></tr>
    </thead>
    <tbody>
      <tr>
        <td>06:00 <span class="tag">Via Mococa</span></td>
        <td>07:00</td>
        <td>08:00</td>
      </tr>
    </tbody>
  </table>
</div>

<div id="sj-tir">
  <table>
    <thead>
      <tr><th>Horário</th><th>Observação</th></tr>
    </thead>
    <tbody>
      <tr><td>05:20</td><td>Diário</td></tr>
    </tbody>
  </table>
</div>

<div id="scz">
  <table>
    <thead>
      <tr><th>Origem</th><th>Destino</th><th>Horário</th><th>Frequência</th></tr>
    </thead>
    <tbody>
      <tr>
        <td>Santa Cruz de Minas</td>
        <td>São João Del Rei</td>
        <td>05:40</td>
        <td>Seg a Sex</td>
      </tr>
    </tbody>
  </table>
</div>
"""


class EdilsonOffline(EdilsonScraper):
    """Edilson real servindo HTML fixo — sem Playwright, sem rede."""

    def __init__(self, html: str):
        super().__init__(1, "viacao-edilson", "https://exemplo.test/horarios.html")
        self._html = html

    async def __aenter__(self) -> EdilsonOffline:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    async def fetch_page(self, url: str, wait_selector: str | None = None) -> str:
        return self._html


@pytest.fixture
def _sem_pausas(monkeypatch):
    """Remove as pausas entre requisições do scrape_all (1s por rota)."""

    async def _dormir(_segundos):
        return None

    monkeypatch.setattr("asyncio.sleep", _dormir)


@pytest.mark.asyncio
async def test_edilson_via_orquestrador_persiste_rotas_e_horarios(db_session, _sem_pausas):
    empresa = await make_empresa(db_session, nome="Viação Edilson", slug="viacao-edilson")

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=lambda _empresa: EdilsonOffline(HTML),
        processar_observacoes=fake_processar_observacoes(),
        hoje=date(2026, 1, 1),
    )

    assert resultados["success"] == 1

    rotas = (
        (
            await db_session.execute(
                select(Rota).where(Rota.empresa_id == empresa.id).order_by(Rota.numero)
            )
        )
        .scalars()
        .all()
    )
    assert [r.numero for r in rotas] == ["100", "101", "102"]
    assert rotas[0].nome == "Tiradentes x São João Del Rei"
    assert rotas[2].origem == "Santa Cruz de Minas"

    por_rota = {}
    for rota in rotas:
        horarios = (
            (await db_session.execute(select(Horario).where(Horario.rota_id == rota.id)))
            .scalars()
            .all()
        )
        por_rota[rota.numero] = horarios

    # 100: 06:00 seg-sex (5) + 07:00 sáb + 08:00 dom
    assert len(por_rota["100"]) == 7
    seg = [h for h in por_rota["100"] if h.dia_semana == 0]
    assert seg[0].hora.strftime("%H:%M") == "06:00"
    assert seg[0].observacao == "Via Mococa"

    # 101: tabela "Horário/Observação" com "Diário" → sete dias
    assert len(por_rota["101"]) == 7

    # 102: layout Santa Cruz com frequência "Seg a Sex"
    assert len(por_rota["102"]) == 5

    assert resultados["details"][0]["horarios_updated"] == 19


@pytest.mark.asyncio
async def test_linha_complementar_de_santa_cruz_nao_entra_na_aba():
    """Regressão: o 05:20 de Santa Cruz virava saída diária de Tiradentes.

    A aba de Tiradentes traz, abaixo do quadro oficial, a "Linha complementar"
    que sai de Santa Cruz. Só o quadro da seção "Saída de Tiradentes" é da aba.
    """
    html = """
    <button class="tab-btn" data-target="tir-sj">Tiradentes x SJDR</button>
    <div id="tir-sj">
      <section>
        <header>Saída de Tiradentes Sentido São João del-Rei Quadro oficial</header>
        <table>
          <thead><tr><th>Seg. a Sexta</th><th>Sábado</th><th>Domingo</th></tr></thead>
          <tbody><tr><td>05:50 Mococa</td><td>07:00</td><td>07:00</td></tr></tbody>
        </table>
      </section>
      <section>
        <header>Saída de Santa Cruz Sentido Tiradentes Linha complementar</header>
        <table>
          <thead><tr><th>Horário</th><th>Observação</th></tr></thead>
          <tbody><tr><td>05:20</td><td>Diário</td></tr></tbody>
        </table>
      </section>
    </div>
    """
    scraper = EdilsonOffline(html)
    (rota,) = await scraper.parse_rotas(html)
    horarios = await scraper.parse_horarios(html, rota)

    assert {h["hora"] for h in horarios} == {"05:50", "07:00"}
