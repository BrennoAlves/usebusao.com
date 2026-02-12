"""
Scraper para Viação Presidente.
Website: https://presidentesjdr.com.br/

Estrutura:
- Linhas são exibidas em Elementor Toggle (accordion)
- Cada toggle tem um título como "3071. CONCEIÇÃO DA BARRA DE MINAS / SÃO JOÃO DEL REI"
- Ao expandir o toggle, há um link "Visualizar Linha" para o PDF
- PDFs estão em: https://presidentesjdr.com.br/linhas/XXXX.pdf

Formato dos PDFs:
- Idêntico ao da Viação Del Rei (mesma estrutura de colunas/headers)
- Lado esquerdo: Saída da cidade de origem
- Lado direito: Saída da cidade de destino
- Cada lado tem colunas por dia: Segunda à Sexta, Sábado, Domingo e Feriado

ATENÇÃO: O site tem um aviso com link para viacaodelrei.com.br
(algumas linhas foram transferidas). O scraper ignora esses links.
"""
import re
from urllib.parse import urljoin

from ..custom_types import RotaScrapedData
from .delrei import DelReiScraper
from .constants import SKIP_LINE_TERMS


class PresidenteScraper(DelReiScraper):
    """
    Scraper para Viação Presidente.

    Herda do DelReiScraper reutilizando todo o parsing de PDF
    (download, detecção de colunas, extração de horários, notas, observações).

    A diferença principal é o parse_rotas: a Presidente usa Elementor Toggle
    (accordion) ao invés de Elementor Flip Boxes.
    """

    def get_wait_selector(self) -> str:
        """Aguarda os toggles do Elementor carregarem."""
        return ".elementor-toggle-item"

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """
        Extrai rotas da página da Presidente.

        As rotas estão em Elementor Toggles com estrutura:
        - Título: .elementor-toggle-title com texto "3071. CONCEIÇÃO DA BARRA..."
        - Conteúdo expandido: .elementor-tab-content com link para PDF

        Ignora qualquer link que aponte para viacaodelrei.com.br.
        """
        soup = self.parse_html(html)
        rotas: list[RotaScrapedData] = []

        # Busca todos os itens de toggle
        toggle_items = soup.select(".elementor-toggle-item")

        for item in toggle_items:
            # Pegar o título do toggle
            title_elem = item.select_one(".elementor-tab-title, .elementor-toggle-title")
            if not title_elem:
                continue

            title_text = title_elem.get_text(strip=True)

            # Ignorar anúncios/comunicados
            if self._is_announcement(title_text):
                self.logger.info(f"Ignorando anúncio: {title_text}")
                continue

            # Extrair número da rota do título
            # Formatos: "3071. CONCEIÇÃO..." ou "3825.A. SÃO JOÃO..."
            match = re.match(r'(\d+\.?\w?)\.\s*(.+)', title_text.strip())
            if not match:
                # Tentar formato alternativo
                match = re.match(r'(\d+)\s*[-–.]\s*(.+)', title_text.strip())
                if not match:
                    continue

            numero = match.group(1).rstrip('.')

            # Buscar link do PDF no conteúdo do toggle
            content_elem = item.select_one(".elementor-tab-content")
            pdf_url = None

            if content_elem:
                # Buscar links para PDF
                links = content_elem.select("a[href]")
                for link in links:
                    href = str(link.get("href", ""))

                    # SEGURANÇA: Ignorar links para a Del Rei
                    if "viacaodelrei" in href.lower():
                        self.logger.info(f"Ignorando link da Del Rei: {href}")
                        continue

                    # Aceitar apenas PDFs do domínio da Presidente
                    if href.endswith(".pdf"):
                        pdf_url = urljoin(self.base_url, href)
                        break

            # Se não encontrou link no conteúdo, construir URL padrão
            if not pdf_url:
                pdf_url = f"https://presidentesjdr.com.br/linhas/{numero}.pdf"

            rota: RotaScrapedData = {
                "numero": numero,
                "nome": f"Linha {numero}",  # Será atualizado pelo parsing do PDF
                "origem": None,
                "destino": None,
                "tipo": None,
                "url": pdf_url,
            }

            # Evitar duplicatas
            if not any(r["numero"] == numero for r in rotas):
                if self.validate_rota(dict(rota)):
                    rotas.append(rota)
                    self.logger.info(f"Rota encontrada: {numero} -> {pdf_url}")

        # Ordenar por número da rota
        rotas.sort(key=lambda r: r["numero"])

        self.logger.info(f"Total de rotas encontradas: {len(rotas)}")
        return rotas

    def _extract_info_from_pdf(self, palavras: list, numero: str) -> dict:
        """Extrai informações da rota dos PDFs da Presidente.

        Os PDFs da Presidente têm formato específico:
        - Título: "QUADRO DE HORÁRIO DA LINHA XXXX - ORIGEM \\ DESTINO"
          (pode quebrar em múltiplas linhas)
        - Headers de coluna: "SAÍDA DE [CIDADE]" para cada lado

        Usa os headers "SAÍDA DE" como fonte primária para origem/destino,
        pois são mais confiáveis que o título (que pode quebrar em linhas).
        """
        info: dict[str, str | None] = {
            "nome": None,
            "origem": None,
            "destino": None,
            "descricao": None,
            "observacoes": None,
        }

        linhas = self._agrupar_palavras_em_linhas(palavras)

        # --- Estratégia principal: extrair dos headers "SAÍDA DE/DA/DO X" ---
        saidas = self._extrair_saida_labels(linhas)

        if len(saidas) >= 2:
            info["origem"] = saidas[0]
            info["destino"] = saidas[1]
            info["nome"] = f"{saidas[0]} / {saidas[1]}"
        elif len(saidas) == 1:
            info["origem"] = saidas[0]

        # --- Fallback: extrair do título do PDF ---
        if not info["nome"]:
            nome_titulo = self._extrair_nome_do_titulo(linhas, numero)
            if nome_titulo:
                info["nome"] = nome_titulo
                # Tentar extrair origem/destino do título se não veio do SAÍDA
                if not info["origem"]:
                    for sep in ['\\', '/', ' - ', ' – ']:
                        if sep in nome_titulo:
                            parts = nome_titulo.split(sep, 1)
                            if len(parts) == 2 and all(
                                len(p.strip()) > 2 for p in parts
                            ):
                                info["origem"] = parts[0].strip()
                                info["destino"] = parts[1].strip()
                                break

        # Extrair observações
        observacoes = self._extrair_observacoes(linhas)
        if observacoes:
            info["observacoes"] = observacoes

        return info

    def _extrair_saida_labels(self, linhas: list[str]) -> list[str]:
        """Extrai nomes de cidades dos headers 'SAÍDA DE/DA/DO X' do PDF.

        Pode haver 2 labels na mesma linha (lado esquerdo e direito) ou
        em linhas separadas. Ignora labels genéricos como 'CIDADE' ou 'TREVO'.
        """
        genericos = {'CIDADE', 'TREVO', 'BAIRRO'}
        saidas: list[str] = []

        for linha in linhas:
            # Encontrar todas as ocorrências de "SAÍDA D[E/A/O] " na linha
            matches = list(re.finditer(
                r'SA[IÍ]DA\s+D[AEOU]\s+', linha, flags=re.IGNORECASE
            ))
            for i, m in enumerate(matches):
                start = m.end()
                # Capturar até o próximo SAÍDA ou fim da linha
                end = (
                    matches[i + 1].start()
                    if i + 1 < len(matches)
                    else len(linha)
                )
                cidade = linha[start:end].strip()

                if not cidade or len(cidade) < 3:
                    continue

                # Limpar termos de cabeçalho que podem estar grudados ao final
                cidade = re.split(
                    r'\s+(?:SEGUNDA|SEG\b|SÁBADO|SABADO|DOMINGO|DOM\b|FERIADO)',
                    cidade, flags=re.IGNORECASE
                )[0].strip()

                # Ignorar labels genéricos
                if cidade.upper() in genericos:
                    continue

                if cidade and len(cidade) >= 3:
                    saidas.append(cidade)

        return saidas

    def _extrair_nome_do_titulo(
        self, linhas: list[str], numero: str
    ) -> str | None:
        """Extrai o nome da rota do título do PDF, juntando linhas quebradas.

        Trata títulos como:
        - "QUADRO DE HORÁRIO DA LINHA 3134 - SÃO JOÃO DEL REI \\ CORONEL XAVIER CHAVES"
        - "LINHA 3517 - SÃO JOÃO DEL REI \\ TIRADENTES"
        """
        titulo_partes: list[str] = []
        capturando = False
        schedule_terms = [
            'SAÍDA', 'SAIDA', 'SEGUNDA', 'SEG A SEX',
            'SÁBADO', 'SABADO', 'DOMINGO'
        ]

        for linha in linhas:
            linha_upper = linha.upper()

            if 'LINHA' in linha_upper and (
                re.search(r'\b' + re.escape(numero) + r'\b', linha)
            ):
                capturando = True
                titulo_partes.append(linha)
                continue

            if capturando:
                # Parar quando encontrar headers de horários
                if any(term in linha_upper for term in schedule_terms):
                    break
                if re.match(r'^[\d:\s]+$', linha.strip()):
                    break
                titulo_partes.append(linha)
                if len(titulo_partes) >= 3:
                    break

        if not titulo_partes:
            return None

        titulo = ' '.join(titulo_partes)

        # Extrair nome: remove "QUADRO DE HORÁRIO DA LINHA XXXX -"
        numero_escaped = re.escape(numero)
        match = re.search(
            r'LINHA\s*' + numero_escaped + r'\s*[-–]\s*(.+)',
            titulo, re.IGNORECASE
        )
        if match:
            nome = match.group(1).strip()
            # Limpar artefatos comuns
            nome = re.sub(r'\s+', ' ', nome)
            return nome

        return None
