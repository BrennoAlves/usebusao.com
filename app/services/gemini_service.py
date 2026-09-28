"""Service for processing route observations using Google Gemini AI."""

import json
import re

from ..config import get_logger, get_settings

logger = get_logger()

PROMPT_OBSERVACOES = """Você é um assistente que analisa observações/legendas de linhas de ônibus brasileiras.

Receba o texto bruto abaixo extraído de um PDF de quadro de horários e:

1. Identifique cada sigla/label (ex: "EL/EST", "UNIPTAN/GOUVEA") e sua descrição
2. Filtre APENAS informações úteis para o passageiro:
   - Itinerário e pontos de parada
   - Dias de funcionamento (ex: "apenas dias letivos")
   - Variações de rota
   - Empresa operadora
3. REMOVA completamente:
   - Telefones, emails, sites, URLs
   - Propagandas e promoções
   - Datas de versão do documento
   - Referências a links ou "clique aqui"
   - Texto genérico como "para saber quais outras linhas...", "consultar o quadro de horário"

4. Retorne APENAS um JSON válido (sem markdown, sem ```), no formato:
[{{"sigla": "EL/EST", "descricao": "Saindo do Elvas ate a Estacao via Linha 100 - Cidade/Trevo"}}]

Se não houver observações úteis, retorne: []

Texto bruto:
{texto}"""


PROMPT_EDICAO_HORARIOS = """Voce e um assistente especializado em editar quadros de horarios de onibus.

REGRAS:
1. Receba o quadro de horarios atual em JSON e a instrucao do usuario
2. Aplique EXATAMENTE as alteracoes solicitadas
3. NAO altere horarios que nao foram mencionados
4. Mantenha a ordenacao por hora (crescente)
5. Retorne SEMPRE um JSON valido (sem markdown, sem ```)
6. Em "uteis", a saida que tem o campo "dias" (lista com 0=seg a 4=sex) NAO roda todos os
   dias uteis. Mantenha o campo nas saidas que ja o tem e nao o acrescente nas outras, a menos
   que a instrucao peca para mudar os dias

FORMATO DE ENTRADA - Quadro atual:
{schedule_json}

HISTORICO DA CONVERSA:
{history_text}

INSTRUCAO DO USUARIO:
{user_message}

FORMATO DE SAIDA - Retorne APENAS um JSON no formato:
{{
  "explicacao": "Descricao curta do que foi alterado",
  "horarios": {{
    "uteis": [{{"hora": "HH:MM", "observacao": "...", "nota": "..."}}],
    "sabado": [{{"hora": "HH:MM", "observacao": "...", "nota": "..."}}],
    "domingo": [{{"hora": "HH:MM", "observacao": "...", "nota": "..."}}]
  }}
}}

Se a instrucao nao fizer sentido ou for ambigua, retorne:
{{
  "explicacao": "Desculpe, nao entendi. Pode reformular?",
  "horarios": null
}}"""


class GeminiService:
    """Process route observations using Google Gemini AI."""

    def __init__(self):
        self._client = None

    def _get_client(self):
        """Lazy-initialize the Gemini client."""
        if self._client is None:
            from google import genai

            settings = get_settings()
            self._client = genai.Client(api_key=settings.gemini_api_key)
        return self._client

    async def processar_observacoes(self, texto_bruto: str) -> str | None:
        """
        Process raw observation text through Gemini.

        Args:
            texto_bruto: Raw text extracted from PDF legends section

        Returns:
            Formatted observation string, or raw text as fallback
        """
        settings = get_settings()

        if not settings.gemini_enabled or not settings.gemini_api_key:
            logger.info("Gemini disabled or no API key, returning raw text")
            return texto_bruto

        if not texto_bruto or len(texto_bruto.strip()) < 10:
            return None

        try:
            client = self._get_client()
            prompt = PROMPT_OBSERVACOES.format(texto=texto_bruto)

            response = await client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
            )
            result_text = response.text.strip()

            # Parse JSON response
            parsed = self._parse_response(result_text)
            if parsed:
                return self._format_observacoes(parsed)

            # If parsing failed but we got text, return raw
            logger.warning(
                f"Gemini returned non-JSON response: {result_text[:200]}, using raw text as fallback"
            )
            return texto_bruto

        except Exception as e:
            logger.error(f"Gemini API error: {e}, using raw text as fallback")
            return texto_bruto

    def _parse_response(self, text: str) -> list[dict] | dict | None:
        """Parse Gemini JSON response, handling common formatting issues."""
        # Remove markdown code block markers if present
        cleaned = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
        cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
        cleaned = cleaned.strip()

        try:
            data = json.loads(cleaned)
            if isinstance(data, list | dict):
                return data
        except json.JSONDecodeError:
            pass

        # Try to find JSON array in the text
        match = re.search(r"\[.*\]", cleaned, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass

        # Try to find JSON object in the text
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                pass

        return None

    async def processar_edicao_horarios(
        self,
        schedule_data: dict,
        user_message: str,
        history: list[dict] | None = None,
    ) -> dict:
        """
        Process a natural language schedule editing instruction via Gemini.

        Args:
            schedule_data: Current schedule grouped as {uteis, sabado, domingo}
            user_message: User's editing instruction in natural language
            history: Optional conversation history [{role, content}]

        Returns:
            Dict with {explicacao: str, horarios: dict|None}
        """
        settings = get_settings()

        if not settings.gemini_enabled or not settings.gemini_api_key:
            return {"explicacao": "Gemini AI esta desabilitado.", "horarios": None}

        history_text = "(primeira mensagem)"
        if history:
            parts = []
            for msg in history[-10:]:
                role = "Usuario" if msg["role"] == "user" else "Assistente"
                parts.append(f"{role}: {msg['content']}")
            history_text = "\n".join(parts)

        prompt = PROMPT_EDICAO_HORARIOS.format(
            schedule_json=json.dumps(schedule_data, ensure_ascii=False, indent=2),
            history_text=history_text,
            user_message=user_message,
        )

        try:
            client = self._get_client()
            response = await client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
            )
            result_text = response.text.strip()

            parsed = self._parse_response(result_text)
            if parsed and isinstance(parsed, dict):
                return {
                    "explicacao": parsed.get("explicacao", "Alteracoes aplicadas."),
                    "horarios": parsed.get("horarios"),
                }

            logger.warning(
                f"Gemini schedule edit returned unparseable response: {result_text[:300]}"
            )
            return {"explicacao": result_text, "horarios": None}

        except Exception as e:
            logger.error(f"Gemini schedule edit error: {e}")
            return {"explicacao": f"Erro ao processar: {e}", "horarios": None}

    def _format_observacoes(self, items: list[dict]) -> str | None:
        """Format parsed observation items into a readable string."""
        if not items:
            return None

        parts = []
        for item in items:
            sigla = item.get("sigla", "").strip()
            descricao = item.get("descricao", "").strip()
            if sigla and descricao:
                parts.append(f"{sigla}: {descricao}")
            elif descricao:
                parts.append(descricao)

        return "\n".join(parts) if parts else None
