from datetime import datetime
from typing import Any
from ..custom_types import RotaScrapedData, HorarioScrapedData, ScrapeResult
from bs4 import BeautifulSoup
from .playwright_base import PlaywrightBaseScraper, PlaywrightScraperError
import re

class EdilsonScraper(PlaywrightBaseScraper):
    """
    Scraper for Viação Edilson.
    Website: https://viacaoedilson.com.br/horarios.html
    """

    def get_wait_selector(self) -> str:
        return "table"

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """
        Extract routes from the tabs.
        The site uses tabs to switch between routes (directions).
        """
        soup = self.parse_html(html)
        rotas = []

        # Tabs define the major directions
        tabs = soup.find_all('button', class_='tab-btn')
        
        for tab in tabs:
            target_id = tab.get('data-target')
            tab_name = tab.get_text(strip=True)
            
            # Map known IDs to route numbers or generate them
            route_number = target_id  # fallback
            
            if target_id == 'tir-sj':
                route_number = "100" 
                name = "Tiradentes x São João Del Rei"
            elif target_id == 'sj-tir':
                route_number = "101"
                name = "São João Del Rei x Tiradentes"
            elif target_id == 'scz':
                route_number = "102"
                name = "Santa Cruz"

            # Determine route type based on tab ID or name
            is_santa_cruz = target_id == 'scz'

            rota: RotaScrapedData = {
                "numero": str(route_number) if route_number else "",
                "nome": name,
                "origem": "Tiradentes" if "Tiradentes" in name and name.startswith("Tiradentes") else "São João Del Rei" if "São João" in name and name.startswith("São João") else "Desconhecido",
                "destino": "São João Del Rei" if "São João" in name and name.endswith("Del Rei") else "Tiradentes" if "Tiradentes" in name and name.endswith("Tiradentes") else "Desconhecido",
                "tipo": "intermunicipal",
                "url": self.base_url,
                "meta": {  # type: ignore[typeddict-unknown-key]
                    "tab_id": target_id, 
                    "type": "santa_cruz" if is_santa_cruz else "standard"
                }
            }
            rotas.append(rota)
            
        return rotas

    async def parse_horarios(self, html: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """
        Parse schedules for a specific route.
        Since it's a SPA-like tab system, the HTML likely contains all tables hidden or visible.
        We can parse the specific div for the route.
        """
        soup = self.parse_html(html)
        horarios = []
        
        # Access meta using cast or ignore since it's not in TypedDict definition
        meta = rota_data.get("meta", {}) # type: ignore[misc]
        if not isinstance(meta, dict):
            meta = {}
            
        tab_id = meta.get("tab_id")
        if not tab_id:
            return []

        # Find the panel for this route
        panel = soup.find('div', id=tab_id)
        if not panel:
            self.logger.warning(f"Panel for route {rota_data['numero']} ({tab_id}) not found")
            return []

        # Find rows in the table
        # Structure seems to be: table > tbody > tr
        # Headers: table > thead > tr > th (Segunda a Sexta, Sábado, Domingo)
        
        table = panel.find('table')
        if not table:
             return []
             
        if meta.get("type") == "santa_cruz":
            return self._parse_santa_cruz(table)

        # Standard Weekly Format (Seg-Sex, Sab, Dom)
        headers = [th.get_text(strip=True).lower() for th in table.find_all('th')]
        col_map = {}
        for idx, header in enumerate(headers):
            if 'sexta' in header:
                col_map[idx] = [0, 1, 2, 3, 4] # Seg-Sex
            elif 'sábado' in header or 'sabado' in header:
                col_map[idx] = [5]
            elif 'domingo' in header:
                col_map[idx] = [6] # Dom/Feriado usually

        tbody = table.find('tbody')
        rows = tbody.find_all('tr') if tbody else []
        
        for row in rows:
            cells = row.find_all('td')
            for idx, cell in enumerate(cells):
                if idx not in col_map:
                    continue
                
                content = cell.get_text(" ", strip=True) # Get text with spaces for tags
                if not content or content == "-":
                    continue
                
                # Extract time and observation
                time_match = re.search(r'(\d{2}:\d{2})', content)
                if not time_match:
                    continue
                
                hora = time_match.group(1)
                obs_text = content.replace(hora, "").strip()
                
                tag = cell.find('span', class_='tag')
                if tag:
                    tag_text = tag.get_text(strip=True)
                    if tag_text not in obs_text:
                         obs_text = (obs_text + " " + tag_text).strip()

                # Normalize observation to be friendly "Via X"
                final_obs = None
                
                if obs_text:
                    clean_obs = obs_text.lower()
                    
                    # If it's just "direto", maybe keep it as is or uppercase
                    # If it's "Mococa", make it "Via Mococa"
                    
                    if 'mococa' in clean_obs: 
                        final_obs = "Via Mococa"
                        if 'direto' in clean_obs: final_obs += " (Direto)"
                    elif 'iago' in clean_obs: 
                        final_obs = "Via Iago"
                    elif 'rodoviária' in clean_obs or 'rodoviaria' in clean_obs: 
                        final_obs = "Via Rodoviária"
                    elif 's. cruz' in clean_obs or 'santa cruz' in clean_obs:
                        final_obs = obs_text # Keep original for Santa Cruz references in standard lines
                    else:
                        final_obs = obs_text # Default to whatever text is there
                
                for dia in col_map[idx]:
                    horario: HorarioScrapedData = {
                        "dia_semana": dia,
                        "hora": hora,
                        "observacao": final_obs,
                        "nota": None,
                    }
                    if horario not in horarios:
                        horarios.append(horario)

        return horarios

    async def scrape_all(self) -> ScrapeResult:
        """Override to compute content hash from the HTML page."""
        result: ScrapeResult = {
            "rotas": [],
            "horarios": {},
            "hashes": {},
            "errors": [],
            "started_at": datetime.utcnow().isoformat(),
        }

        try:
            html = await self.fetch_page(self.base_url, self.get_wait_selector())
            content_hash = self.compute_hash(html.encode("utf-8"))

            rotas = await self.parse_rotas(html)
            result["rotas"] = rotas

            self.logger.info(f"Found {len(rotas)} routes")

            for rota in rotas:
                url = rota.get("url")
                if url:
                    try:
                        horarios = await self.parse_horarios(html, rota)
                        result["horarios"][rota["numero"]] = horarios
                        result["hashes"][rota["numero"]] = content_hash
                        self.logger.info(f"Route {rota['numero']}: {len(horarios)} schedules")
                    except PlaywrightScraperError as e:
                        error_msg = f"Error scraping route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

        except PlaywrightScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result

    def _parse_santa_cruz(self, table) -> list[HorarioScrapedData]:
        """Helper to parse Santa Cruz specific table format"""
        headers = [th.get_text(strip=True).lower() for th in table.find_all('th')]
        
        idx_origem = -1
        idx_destino = -1
        idx_horario = -1
        idx_freq = -1
        
        for i, h in enumerate(headers):
            if 'origem' in h: idx_origem = i
            elif 'destino' in h: idx_destino = i
            elif 'horário' in h or 'horario' in h: idx_horario = i
            elif 'frequência' in h or 'frequencia' in h: idx_freq = i
        
        horarios = []
        rows = table.find('tbody').find_all('tr')
        for row in rows:
            cells = row.find_all('td')
            if len(cells) < 3: continue
            
            origem = cells[idx_origem].get_text(strip=True) if idx_origem >= 0 else None
            horario_raw = cells[idx_horario].get_text(strip=True) if idx_horario >= 0 else None
            freq = cells[idx_freq].get_text(strip=True).lower() if idx_freq >= 0 else "diario"
            
            if not horario_raw: continue
            
            time_match = re.search(r'(\d{2}:\d{2})', horario_raw)
            if not time_match: continue
            hora = time_match.group(1)
            
            dias = []
            freq_clean = freq.lower()
            
            if 'diário' in freq_clean or 'diario' in freq_clean:
                dias = [0, 1, 2, 3, 4, 5, 6]
            elif 'seg' in freq_clean and 'sex' in freq_clean:
                dias = [0, 1, 2, 3, 4]
            elif 'sab' in freq_clean or 'sáb' in freq_clean:
                dias = [5]
            elif 'dom' in freq_clean:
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
                    "nota": None,
                }
                if horario not in horarios:
                    horarios.append(horario)

        return horarios
