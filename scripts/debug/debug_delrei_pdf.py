import asyncio
import re
import tempfile
import httpx
import pdfplumber

class DelReiDebugger:
    def __init__(self):
        self.logger = self
    
    def info(self, msg):
        print(f"[INFO] {msg}")
        
    def warning(self, msg):
        print(f"[WARN] {msg}")
        
    def error(self, msg):
        print(f"[ERROR] {msg}")

    async def debug_route(self, numero: str):
        pdf_url = f"https://viacaodelrei.com.br/linha/{numero}.pdf"
        print(f"Checking URL: {pdf_url}")
        
        async with httpx.AsyncClient(timeout=30) as client:
            try:
                response = await client.get(pdf_url)
                response.raise_for_status()
                pdf_bytes = response.content
                print(f"Downloaded {len(pdf_bytes)} bytes")
            except Exception as e:
                print(f"Failed to download: {e}")
                return

        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()

            with pdfplumber.open(tmp.name) as pdf:
                if not pdf.pages:
                    print("No pages in PDF")
                    return

                pagina = pdf.pages[0]
                largura_pagina = pagina.width
                centro_x = largura_pagina / 2
                print(f"Page width: {largura_pagina}, Center: {centro_x}")

                palavras = pagina.extract_words(x_tolerance=1)
                print(f"Extracted {len(palavras)} words")
                
                print("\n--- All Extracted Words ---")
                for p in palavras:
                     print(f"'{p['text']}' (x={p['x0']:.1f}, top={p['top']:.1f})")

                colunas = self._detectar_colunas(palavras, centro_x)
                
                print(f"\nDetected {len(colunas)} columns")
                for col in colunas:
                    print(f"  {col}")

    # Copied from DelReiScraper
    def _detectar_colunas(self, palavras: list, centro_x: float) -> list[dict]:
        cabecalhos = {
            'seg_sex': [],
            'sabado': [],
            'domingo': [],
        }

        for p in palavras:
            texto = p['text'].upper()
            x = p['x0']

            if texto in ['SEGUNDA', 'SEG', 'SEGUNDA,']:
                cabecalhos['seg_sex'].append(x)
            elif texto in ['SÁBADO', 'SABADO', 'SAB', 'SÁBADOS']:
                cabecalhos['sabado'].append(x)
            elif texto in ['DOMINGO', 'DOM', 'DOMINGOS']:
                cabecalhos['domingo'].append(x)
            elif texto in ['SEXTA-FEIRA', 'SEXTA-FEIRAS'] and x not in cabecalhos['seg_sex']:
                palavras_proximas = [
                    pw for pw in palavras
                    if abs(pw['x0'] - x) < 100 and abs(pw['top'] - p['top']) < 15
                ]
                tem_segunda = any(
                    pw['text'].upper() in ['SEGUNDA', 'SEGUNDA,', 'SEG']
                    for pw in palavras_proximas
                )
                if not tem_segunda:
                    cabecalhos['seg_sex'].append(x)

        print("\n--- Detected Headers ---")
        print(cabecalhos)

        if not cabecalhos['seg_sex'] and not cabecalhos['sabado'] and not cabecalhos['domingo']:
            return []

        # ... (simplified logic for debug: just return raw headers to see what we found)
        # But wait, I need to see if the logic works.
        
        # Simplified reconstruction of columns
        colunas = []
        has_pairs = (
            len(cabecalhos['seg_sex']) >= 2 or
            len(cabecalhos['sabado']) >= 2 or
            len(cabecalhos['domingo']) >= 2
        )
        
        # ... logic copy ...
        
        if has_pairs:
            seg_sorted = sorted(cabecalhos['seg_sex'])
            sab_sorted = sorted(cabecalhos['sabado'])
            dom_sorted = sorted(cabecalhos['domingo'])

            seg_esq = [seg_sorted[0]] if seg_sorted else []
            seg_dir = [seg_sorted[1]] if len(seg_sorted) > 1 else []

            sab_esq = [sab_sorted[0]] if sab_sorted else []
            sab_dir = [sab_sorted[1]] if len(sab_sorted) > 1 else []

            dom_esq = [dom_sorted[0]] if dom_sorted else []
            dom_dir = [dom_sorted[1]] if len(dom_sorted) > 1 else []
        else:
            seg_esq = [x for x in cabecalhos['seg_sex'] if x < centro_x]
            sab_esq = [x for x in cabecalhos['sabado'] if x < centro_x]
            dom_esq = [x for x in cabecalhos['domingo'] if x < centro_x]

            seg_dir = [x for x in cabecalhos['seg_sex'] if x >= centro_x]
            sab_dir = [x for x in cabecalhos['sabado'] if x >= centro_x]
            dom_dir = [x for x in cabecalhos['domingo'] if x >= centro_x]
            
        print(f"Split: seg_esq={seg_esq}, seg_dir={seg_dir}")
        
        return [{"mock": "column"}] # Just valid if non-empty

if __name__ == "__main__":
    debugger = DelReiDebugger()
    asyncio.run(debugger.debug_route("106"))
