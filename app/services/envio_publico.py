"""Envio público: o portão anti-spam dos formulários abertos do site.

Três formulários recebem texto de quem não está autenticado — contato, adoção e
reporte de problema. Antes deste módulo cada um tinha a sua pilha e a sua
filosofia; aqui a decisão é uma só e a **política de cada formulário é dado**
(``PoliticaEnvio``), não código copiado.

``avaliar_envio`` devolve um destes vereditos:

* ``"aceito"`` — segue o fluxo. ``motivos`` não-vazio = salvar marcado como suspeito.
* ``"descartado"`` — sinal inequívoco de bot; o chamador finge sucesso para não
  revelar a detecção.
* ``"bloqueado"`` — recusa honesta, com o motivo para o chamador traduzir.
* ``"limitado"`` — estourou o rate-limit por IP.

Os motivos são códigos estáveis (``"honeypot"``, ``"token_invalido"``,
``"token_expirado"``, ``"turnstile"``, ``"humano"``, ``"limite"``): o texto que o
usuário lê é escolha de quem responde o HTTP, e é diferente em cada formulário.

Nada aqui toca o ORM nem o HTTP. Persistir e responder continua sendo trabalho
do handler — é a única parte que realmente difere entre os três.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import logging
import re
import time
from dataclasses import dataclass

from ..config import get_settings
from ..utils import state_store
from ..utils.erro_log import registrar_erro

logger = logging.getLogger(__name__)

# Janela de validade do token do formulário. O mínimo existe porque nenhum
# humano preenche um formulário em menos de 3s; o máximo impede que um token
# capturado sirva para sempre.
TOKEN_MIN_SEGUNDOS = 3
TOKEN_MAX_SEGUNDOS = 1800


@dataclass(frozen=True)
class PoliticaEnvio:
    """A política anti-spam de um formulário, como dado inspecionável.

    ``camadas`` liga cada verificação: ``"honeypot"``, ``"token"``,
    ``"token_janela"``, ``"turnstile"``, ``"humano"``. O rate-limit por IP roda
    sempre (é o que protege o banco de flood), e ``escopo`` é a chave dele no
    ``state_store``.

    ``"token"`` recusa assinatura forjada; ``"token_janela"`` é separado porque
    cobra *tempo* de preenchimento, e tempo é o indício que mais acusa gente
    real — quem escreve devagar, com foto anexa, estoura a janela sem ser bot.
    Formulário que não pode perder mensagem liga um e deixa o outro.

    ``sinal_forte`` é o veredito para o que só um bot produz (honeypot
    preenchido, token forjado): ``"descartado"`` finge sucesso, ``"bloqueado"``
    responde erro, ``"suspeito"`` **não interrompe** — segue o fluxo marcando,
    para o caso em que perder mensagem custa mais que guardar spam.
    ``sinal_fraco`` decide o que fazer com indício fraco — que um usuário
    legítimo também produz: ``"suspeito"`` salva marcando, ``"bloqueado"``
    recusa.
    """

    escopo: str
    limite: int
    janela: int
    camadas: frozenset[str] = frozenset()
    sinal_forte: str = "bloqueado"
    sinal_fraco: str = "bloqueado"
    # Uploads: extensões admitidas (por magic bytes) e teto de bytes por arquivo.
    imagem_formatos: tuple[str, ...] = ()
    imagem_max_bytes: int = 0


@dataclass(frozen=True)
class Resultado:
    """Veredito de ``avaliar_envio`` mais os códigos de motivo que o sustentam."""

    veredito: str
    motivos: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Token do formulário (HMAC de timestamp)
# ---------------------------------------------------------------------------


def chave_antispam() -> str:
    """Chave HMAC dos tokens de formulário.

    Derivada da ``admin_api_key``: rotacionar a senha do admin invalida todos os
    tokens de formulário em aberto — quem estiver com a página carregada precisa
    recarregar antes de enviar. É o comportamento de hoje; trocar essa
    dependência (por um segredo próprio) é decisão do dono, não deste refactor.
    """
    return f"antispam:{get_settings().admin_api_key}"


def gerar_token() -> str:
    """Token assinado com o instante atual, para embutir no formulário."""
    ts = str(int(time.time()))
    assinatura = hmac.new(chave_antispam().encode(), ts.encode(), hashlib.sha256).hexdigest()
    return f"{ts}.{assinatura}"


def classificar_token(token: str | None) -> str:
    """Classifica o token recebido do formulário.

    - ``"ok"``: assinatura válida e dentro da janela de tempo.
    - ``"expirado"``: assinatura válida, fora da janela (rápido demais ou página
      aberta tempo demais) — pode ser um usuário legítimo.
    - ``"invalido"``: ausente, malformado ou forjado — um navegador real não
      produz isso.
    """
    if not token or "." not in token:
        return "invalido"

    ts_str, _, assinatura = token.partition(".")
    try:
        ts = int(ts_str)
    except ValueError:
        return "invalido"

    esperada = hmac.new(chave_antispam().encode(), ts_str.encode(), hashlib.sha256).hexdigest()
    # .encode(): a assinatura vem do formulário, então pode ter byte não-ASCII
    # e compare_digest com str levantaria TypeError.
    if not hmac.compare_digest(assinatura.encode(), esperada.encode()):
        return "invalido"

    decorrido = time.time() - ts
    if decorrido < TOKEN_MIN_SEGUNDOS or decorrido > TOKEN_MAX_SEGUNDOS:
        return "expirado"

    return "ok"


# ---------------------------------------------------------------------------
# Turnstile (Cloudflare)
# ---------------------------------------------------------------------------


# Códigos que apontam defeito de configuração nosso, não comportamento do
# visitante. Do lado do navegador (``data-error-callback`` do widget):
# 1101xx = sitekey inválida/inexistente/domínio não autorizado, 4000xx = sitekey
# inválida/desativada. Do lado do servidor (``error-codes`` do siteverify):
# secret ausente ou recusado. Qualquer um deles faz o Turnstile reprovar TODO
# envio — foi o que se viu em out–nov/2026, com a sitekey dando 400020 —,
# então vão para o log de erros do admin em vez de virar só "suspeito".
_PREFIXOS_ERRO_CONFIG_WIDGET = ("1101", "4000")
_ERROS_CONFIG_SERVIDOR = frozenset({"missing-input-secret", "invalid-input-secret"})


def _erro_de_config_do_widget(codigo: str | None) -> bool:
    return codigo is not None and codigo.startswith(_PREFIXOS_ERRO_CONFIG_WIDGET)


async def verificar_turnstile(
    token: str | None,
    ip: str | None,
    *,
    falha_aberto: bool = False,
    erro_cliente: str | None = None,
) -> bool:
    """Valida o token do Cloudflare Turnstile pela API (server-side).

    Diferente de um desafio computado no cliente (forjável — qualquer valor que o
    navegador calcula um bot também calcula), o Turnstile devolve um token que só
    a Cloudflare sabe validar.

    Sem ``turnstile_secret_key`` configurada a verificação é **pulada** (retorna
    ``True``) e loga um aviso: é o que faz dev e testes rodarem sem falar com a
    Cloudflare. Em produção o secret é obrigatório — sem ele esta camada não
    protege nada.

    Falha ao *contatar* a Cloudflare é decidida por ``falha_aberto``, que quem
    chama tira da política: formulário que só marca falha **aberto** (não dá para
    condenar o visitante por problema nosso quando ninguém está lá para tentar de
    novo); formulário que bloqueia falha **fechado**, mantendo a porta trancada
    enquanto o autor está na tela e pode reenviar. Token ausente ou recusado pela
    Cloudflare continua ``False`` nos dois casos.

    ``erro_cliente`` é o código que o widget entregou ao ``data-error-callback``
    no navegador (vazio quando o widget não falhou ou nem rodou). Toda reprovação
    é logada com o porquê — token ausente (e o erro do widget, se houve) ou os
    ``error-codes`` da Cloudflare —, para um falso positivo ser diagnosticável.
    """
    secret = get_settings().turnstile_secret_key
    if not secret:
        logger.warning("TURNSTILE_SECRET_KEY não configurada — verificação anti-bot pulada.")
        return True
    erro_cliente = (erro_cliente or "").strip()[:40] or None
    if not token:
        logger.warning(
            "Turnstile reprovou: token ausente (erro do widget: %s, ip=%s)",
            erro_cliente or "nenhum",
            ip,
        )
        if _erro_de_config_do_widget(erro_cliente):
            await registrar_erro(
                "turnstile",
                "Widget do Turnstile falhou no navegador por erro de configuração",
                detalhes=f"código {erro_cliente} — confira a sitekey no painel da Cloudflare",
            )
        return False
    try:
        import httpx

        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={"secret": secret, "response": token, "remoteip": ip or ""},
            )
        corpo = resp.json()
    except Exception as exc:
        # Falha de rede/parse ao falar com a Cloudflare. Registra sempre: se
        # persistir, esta camada parou de proteger (ou de deixar passar) em
        # silêncio.
        await registrar_erro(
            "turnstile",
            "Falha ao contatar a API de verificação do Turnstile",
            detalhes=f"{type(exc).__name__}: {exc}",
        )
        return falha_aberto

    if corpo.get("success"):
        return True
    codigos = [str(c) for c in corpo.get("error-codes") or []]
    logger.warning(
        "Turnstile reprovou: error-codes=%s hostname=%s ip=%s",
        ",".join(codigos) or "nenhum",
        corpo.get("hostname"),
        ip,
    )
    if _ERROS_CONFIG_SERVIDOR & set(codigos):
        await registrar_erro(
            "turnstile",
            "Cloudflare recusou o secret do Turnstile",
            detalhes=f"error-codes: {', '.join(codigos)}",
        )
    return False


# ---------------------------------------------------------------------------
# Rate limit por IP (único caminho — o state_store é quem guarda)
# ---------------------------------------------------------------------------


def dentro_do_limite(politica: PoliticaEnvio, ip: str) -> bool:
    """True se o IP ainda cabe na janela da política."""
    return state_store.rate_count(politica.escopo, ip, politica.janela) < politica.limite


def registrar_tentativa(politica: PoliticaEnvio, ip: str) -> None:
    """Consome uma unidade da janela do IP."""
    state_store.rate_record(politica.escopo, ip)


def limpar_tentativas(politica: PoliticaEnvio, ip: str) -> None:
    """Zera a janela do IP (ex.: login que deu certo)."""
    state_store.rate_clear(politica.escopo, ip)


# ---------------------------------------------------------------------------
# O portão
# ---------------------------------------------------------------------------


async def avaliar_envio(
    politica: PoliticaEnvio,
    ip: str,
    *,
    honeypot: str | None = None,
    token: str | None = None,
    turnstile: str | None = None,
    turnstile_erro: str | None = None,
    humano: str | None = None,
) -> Resultado:
    """Aplica a política ao envio e devolve o veredito.

    A ordem é fixa: sinais fortes → rate-limit → sinais fracos. O rate-limit vem
    antes do Turnstile de propósito — quem já estourou o limite não deve custar
    uma ida à Cloudflare.

    Com ``sinal_forte="suspeito"`` nada interrompe: os sinais fortes viram
    motivo e o envio segue para ser salvo marcado.
    """
    camadas = politica.camadas
    # Política que só marca não tem por que parar em nenhum ponto.
    forte_interrompe = politica.sinal_forte != "suspeito"
    motivos: list[str] = []

    if "honeypot" in camadas and honeypot:
        if forte_interrompe:
            return Resultado(politica.sinal_forte, ("honeypot",))
        motivos.append("honeypot")

    status_token = "ok"
    if "token" in camadas:
        status_token = classificar_token(token)
        if status_token == "invalido":
            if forte_interrompe:
                return Resultado(politica.sinal_forte, ("token_invalido",))
            motivos.append("token_invalido")

    if not dentro_do_limite(politica, ip):
        return Resultado("limitado", ("limite",))

    # Sinais fracos: um usuário legítimo também os produz. Quem bloqueia para no
    # primeiro; quem marca suspeito coleta todos, para você triar no painel.
    bloqueia = politica.sinal_fraco == "bloqueado"

    if status_token == "expirado" and "token_janela" in camadas:
        motivos.append("token_expirado")
        if bloqueia:
            return Resultado("bloqueado", tuple(motivos))

    # Quem bloqueia mantém a Cloudflare como porta fechada; quem só marca não
    # pode transformar indisponibilidade nossa em suspeita sobre o visitante.
    if "turnstile" in camadas and not await verificar_turnstile(
        turnstile, ip, falha_aberto=not bloqueia, erro_cliente=turnstile_erro
    ):
        motivos.append("turnstile")
        if bloqueia:
            return Resultado("bloqueado", tuple(motivos))

    if "humano" in camadas and humano != "true":
        motivos.append("humano")
        if bloqueia:
            return Resultado("bloqueado", tuple(motivos))

    return Resultado("aceito", tuple(motivos))


# ---------------------------------------------------------------------------
# Texto
# ---------------------------------------------------------------------------


def sanitizar_texto(texto: str) -> str:
    """Remove tags HTML do texto guardado.

    Único sanitizador de texto de envio público. Só remove tags — **não** escapa.
    Escapar aqui seria escapar duas vezes: o autoescape do Jinja já cuida da
    exibição (nenhum template usa ``|safe`` nestes campos), então um ``&``
    guardado escapado apareceria como ``&amp;`` literal na tela do admin e na
    notificação do cc. Escape é responsabilidade de quem renderiza.
    """
    return re.sub(r"<[^>]+>", "", texto).strip()


def somente_digitos(texto: str) -> str:
    """Mantém só os dígitos (telefone digitado com máscara)."""
    return re.sub(r"\D", "", texto)


# ---------------------------------------------------------------------------
# Imagens
# ---------------------------------------------------------------------------


def _extensao_por_magic_bytes(dados: bytes) -> str | None:
    """Extensão real do arquivo pelos primeiros bytes — a extensão declarada no
    upload não é confiável."""
    if dados[:3] == b"\xff\xd8\xff":
        return "jpg"
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "webp"
    if dados[4:8] == b"ftyp" and dados[8:12] in (b"avif", b"avis", b"mif1"):
        return "avif"
    return None


def checar_imagem(dados: bytes, politica: PoliticaEnvio) -> tuple[str | None, str | None]:
    """Admite (ou não) um upload segundo a política.

    Devolve ``(extensao, motivo)``: com extensão preenchida a imagem passou;
    senão ``motivo`` é ``"grande"`` (acima do teto de bytes) ou ``"formato"``
    (não é imagem, ou é um formato que este formulário não aceita).
    """
    if len(dados) > politica.imagem_max_bytes:
        return None, "grande"
    ext = _extensao_por_magic_bytes(dados)
    if ext is None or ext not in politica.imagem_formatos:
        return None, "formato"
    return ext, None


def comprimir_imagem(
    dados: bytes, max_dim: int, qualidade: int, formato: str = "WEBP"
) -> bytes | None:
    """Reabre a imagem com Pillow, redimensiona e recomprime.

    Confirma que os bytes são mesmo uma imagem (não um arquivo disfarçado),
    descarta EXIF/metadados, reduz para no máximo ``max_dim`` de lado e
    recomprime em WEBP ou JPEG. ``None`` quando a imagem não abre.
    """
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(dados))
        img.verify()  # confirma que é uma imagem válida

        # reabre após verify (que invalida o objeto)
        img = Image.open(io.BytesIO(dados))

        # converte RGBA/P para RGB (WebP/JPEG não lidam bem com transparência)
        if img.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")

        w, h = img.size
        if w > max_dim or h > max_dim:
            ratio = min(max_dim / w, max_dim / h)
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

        saida = io.BytesIO()
        if formato == "JPEG":
            img.save(saida, format="JPEG", quality=qualidade, optimize=True)
        else:
            img.save(saida, format="WEBP", quality=qualidade, method=4)
        return saida.getvalue()
    except Exception:
        return None
