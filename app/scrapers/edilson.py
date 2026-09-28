"""
Scraper para Viação Edilson.

Extrai rotas e horários do site da Viação Edilson,
separando variantes (Mococa, Iago, Direto) em rotas distintas.
"""

import re
import unicodedata

from ..custom_types import HorarioScrapedData, RotaScrapedData
from .playwright_base import PlaywrightBaseScraper


class EdilsonScraper(PlaywrightBaseScraper):
    """Scraper da Viação Edilson (https://viacaoedilson.com.br/horarios.html)."""

    def get_wait_selector(self) -> str:
        return "table"

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """Extrai rotas das abas do site da Edilson (uma aba por direção)."""
        soup = self.parse_html(html)
        rotas = []

        tabs = soup.find_all("button", class_="tab-btn")

        for tab in tabs:
            target_id = tab.get("data-target")
            _tab_name = tab.get_text(strip=True)

            route_number = target_id  # fallback

            if target_id == "tir-sj":
                route_number = "100"
                name = "Tiradentes x São João Del Rei"
            elif target_id == "sj-tir":
                route_number = "101"
                name = "São João Del Rei x Tiradentes"
            elif target_id == "scz":
                route_number = "102"
                name = "Santa Cruz"

            # Determine route type based on tab ID or name
            is_santa_cruz = target_id == "scz"

            if name.startswith("Tiradentes"):
                origem = "Tiradentes"
                destino = "São João Del Rei"
            elif name.startswith("São João"):
                origem = "São João Del Rei"
                destino = "Tiradentes"
            elif is_santa_cruz:
                origem = "Santa Cruz de Minas"
                destino = "São João Del Rei"
            else:
                origem = None
                destino = None

            rota: RotaScrapedData = {
                "numero": str(route_number) if route_number else "",
                "nome": name,
                "origem": origem,
                "destino": destino,
                "tipo": "intermunicipal",
                "url": self.base_url,
                "meta": {  # type: ignore[typeddict-unknown-key]
                    "tab_id": target_id,
                    "type": "santa_cruz" if is_santa_cruz else "standard",
                },
            }
            rotas.append(rota)

        return rotas

    async def parse_horarios(
        self, html: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
        """Extrai horários de uma rota a partir da aba correspondente no HTML."""
        soup = self.parse_html(html)
        horarios = []

        meta = rota_data.get("meta", {})  # type: ignore[misc]
        if not isinstance(meta, dict):
            meta = {}

        tab_id = meta.get("tab_id")
        if not tab_id:
            return []

        panel = soup.find("div", id=tab_id)
        if not panel:
            self.logger.warning(f"Panel for route {rota_data['numero']} ({tab_id}) not found")
            return []

        # Parse ALL tables in the panel (some routes have a second table
        # with daily departures like "05:20 Diário")
        tables = panel.find_all("table")
        if not tables:
            return []

        if meta.get("type") == "santa_cruz":
            return self._parse_santa_cruz(tables[0])

        for table in tables:
            if not _tabela_da_rota(table, rota_data.get("origem")):
                continue
            headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]

            # Detect table type by headers
            col_map = {}
            is_daily_table = False

            for idx, header in enumerate(headers):
                if "sexta" in header:
                    col_map[idx] = [0, 1, 2, 3, 4]
                elif "sábado" in header or "sabado" in header:
                    col_map[idx] = [5]
                elif "domingo" in header:
                    col_map[idx] = [6]
                elif "horário" in header or "horario" in header:
                    col_map[idx] = []  # placeholder, days resolved per-row
                    is_daily_table = True

            tbody = table.find("tbody")
            rows = tbody.find_all("tr") if tbody else []

            for row in rows:
                cells = row.find_all("td")

                if is_daily_table:
                    # "Horário / Observação" format — resolve days from obs
                    self._parse_daily_row(cells, headers, horarios)
                    continue

                for idx, cell in enumerate(cells):
                    if idx not in col_map:
                        continue

                    content = cell.get_text(" ", strip=True)
                    if not content or content == "-":
                        continue

                    time_match = re.search(r"(\d{2}:\d{2})", content)
                    if not time_match:
                        continue

                    hora = time_match.group(1)
                    obs_text = content.replace(hora, "").strip()

                    tag = cell.find("span", class_="tag")
                    if tag:
                        tag_text = tag.get_text(strip=True)
                        if tag_text not in obs_text:
                            obs_text = (obs_text + " " + tag_text).strip()

                    final_obs = self._normalizar_obs(obs_text)

                    for dia in col_map[idx]:
                        horario: HorarioScrapedData = {
                            "dia_semana": dia,
                            "hora": hora,
                            "observacao": final_obs,
                        }
                        if horario not in horarios:
                            horarios.append(horario)

        return horarios

    def _parse_daily_row(self, cells: list, headers: list[str], horarios: list):
        """Interpreta uma linha da tabela Horário/Observação."""
        hora_text = None
        obs_text = ""

        for idx, cell in enumerate(cells):
            header = headers[idx] if idx < len(headers) else ""
            text = cell.get_text(strip=True)

            if "horário" in header or "horario" in header:
                hora_text = text
            elif "observa" in header or "obs" in header:
                obs_text = text

        if not hora_text:
            return

        time_match = re.search(r"(\d{2}:\d{2})", hora_text)
        if not time_match:
            return

        hora = time_match.group(1)
        obs_clean = obs_text.lower()

        # Determine days from observation
        if "diário" in obs_clean or "diario" in obs_clean:
            dias = [0, 1, 2, 3, 4, 5, 6]
        elif "seg" in obs_clean and "sex" in obs_clean:
            dias = [0, 1, 2, 3, 4]
        elif "sab" in obs_clean or "sáb" in obs_clean:
            dias = [5]
        elif "dom" in obs_clean:
            dias = [6]
        else:
            dias = [0, 1, 2, 3, 4, 5, 6]

        for dia in dias:
            horario: HorarioScrapedData = {
                "dia_semana": dia,
                "hora": hora,
            }
            if horario not in horarios:
                horarios.append(horario)

    def _normalizar_obs(self, obs_text: str) -> str | None:
        """Normaliza o texto de observação para formato amigável."""
        if not obs_text:
            return None

        clean_obs = obs_text.lower()

        if "mococa" in clean_obs:
            final_obs = "Via Mococa"
            if "direto" in clean_obs:
                final_obs += " (Direto)"
            return final_obs
        elif "iago" in clean_obs:
            return "Via Iago"
        elif "rodoviária" in clean_obs or "rodoviaria" in clean_obs:
            return "Via Rodoviária"
        elif "s. cruz" in clean_obs or "santa cruz" in clean_obs:
            return obs_text
        elif "direto" in clean_obs:
            return "Direto"
        else:
            return obs_text

    def _parse_santa_cruz(self, table) -> list[HorarioScrapedData]:
        """Interpreta a tabela no formato específico da rota Santa Cruz."""
        headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]

        idx_origem = -1
        _idx_destino = -1
        idx_horario = -1
        idx_freq = -1

        for i, h in enumerate(headers):
            if "origem" in h:
                idx_origem = i
            elif "destino" in h:
                _idx_destino = i
            elif "horário" in h or "horario" in h:
                idx_horario = i
            elif "frequência" in h or "frequencia" in h:
                idx_freq = i

        horarios = []
        rows = table.find("tbody").find_all("tr")
        for row in rows:
            cells = row.find_all("td")
            if len(cells) < 3:
                continue

            origem = cells[idx_origem].get_text(strip=True) if idx_origem >= 0 else None
            horario_raw = cells[idx_horario].get_text(strip=True) if idx_horario >= 0 else None
            freq = cells[idx_freq].get_text(strip=True).lower() if idx_freq >= 0 else "diario"

            if not horario_raw:
                continue

            time_match = re.search(r"(\d{2}:\d{2})", horario_raw)
            if not time_match:
                continue
            hora = time_match.group(1)

            dias = []
            freq_clean = freq.lower()

            if "diário" in freq_clean or "diario" in freq_clean:
                dias = [0, 1, 2, 3, 4, 5, 6]
            elif "seg" in freq_clean and "sex" in freq_clean:
                dias = [0, 1, 2, 3, 4]
            elif "sab" in freq_clean or "sáb" in freq_clean:
                dias = [5]
            elif "dom" in freq_clean:
                dias = [6]
            else:
                dias = [0, 1, 2, 3, 4, 5, 6]

            obs = []
            if origem and "santa cruz" not in origem.lower():
                obs.append(f"Saída de {origem}")

            final_obs = " | ".join(obs) if obs else None

            for dia in dias:
                horario: HorarioScrapedData = {
                    "dia_semana": dia,
                    "hora": hora,
                    "observacao": final_obs,
                }
                if horario not in horarios:
                    horarios.append(horario)

        return horarios


def _chave_lugar(nome: str) -> str:
    """``"São João del-Rei"`` e ``"São João Del Rei"`` viram a mesma chave."""
    texto = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")


def _tabela_da_rota(table, origem: str | None) -> bool:
    """Diz se a tabela é da rota da aba, pela seção "Saída de X" que a envolve.

    A aba "Tiradentes → SJ del-Rei" traz, abaixo do quadro oficial, a
    "Linha complementar" que sai de Santa Cruz. Lida como parte da aba, o
    05:20 de Santa Cruz virava uma saída diária de Tiradentes (e de São João,
    na outra aba) que não existe. Sem seção ou sem origem, a tabela vale.
    """
    secao = table.find_parent("section")
    cabecalho = secao.find("header") if secao else None
    if not cabecalho or not origem:
        return True
    m = re.search(
        r"sa[ií]da de (.+?)(?:\s+sentido\b|$)", cabecalho.get_text(" ", strip=True), re.IGNORECASE
    )
    if not m:
        return True
    return _chave_lugar(m.group(1)) == _chave_lugar(origem)
