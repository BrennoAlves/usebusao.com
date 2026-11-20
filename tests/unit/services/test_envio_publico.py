"""Testes do portão anti-spam dos formulários públicos.

Antes deste módulo, cada uma destas verificações só era alcançável subindo o
ASGI e postando um formulário. Aqui elas são funções puras (menos o rate-limit,
que fala com o state_store) e cada política é um dado que dá para montar no teste.
"""

from __future__ import annotations

import hashlib
import hmac
import time

import pytest

from app.services.envio_publico import (
    PoliticaEnvio,
    avaliar_envio,
    chave_antispam,
    checar_imagem,
    classificar_token,
    gerar_token,
    registrar_tentativa,
    sanitizar_texto,
    somente_digitos,
    verificar_turnstile,
)

# Todas as camadas ligadas: descarta sinal forte em silêncio, marca o fraco.
POL_CONTATO = PoliticaEnvio(
    escopo="teste-contato",
    limite=2,
    janela=600,
    camadas=frozenset({"honeypot", "token", "token_janela", "humano"}),
    sinal_forte="descartado",
    sinal_fraco="suspeito",
    imagem_formatos=("jpg", "png", "webp"),
    imagem_max_bytes=100,
)

# Espelha a política da adoção: tudo bloqueia.
POL_ADOCAO = PoliticaEnvio(
    escopo="teste-adocao",
    limite=1,
    janela=600,
    camadas=frozenset({"honeypot", "token", "token_janela", "humano"}),
    sinal_forte="bloqueado",
    sinal_fraco="bloqueado",
    imagem_formatos=("jpg", "png", "webp", "avif"),
    imagem_max_bytes=100,
)

# Espelha a política do contato de verdade: nada interrompe, tudo só marca, e a
# janela do token fica de fora.
POL_SO_MARCA = PoliticaEnvio(
    escopo="teste-so-marca",
    limite=5,
    janela=600,
    camadas=frozenset({"honeypot", "token"}),
    sinal_forte="suspeito",
    sinal_fraco="suspeito",
)

JPEG = b"\xff\xd8\xff" + b"\x00" * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 8
AVIF = b"\x00\x00\x00\x18ftypavif" + b"\x00" * 8


def _token(idade_segundos: float) -> str:
    """Token com assinatura válida e a idade pedida."""
    ts = str(int(time.time() - idade_segundos))
    sig = hmac.new(chave_antispam().encode(), ts.encode(), hashlib.sha256).hexdigest()
    return f"{ts}.{sig}"


# --- Token ------------------------------------------------------------------


def test_token_recem_gerado_e_rapido_demais_para_humano():
    """O token do próprio servidor, usado na hora, ainda não passou os 3s mínimos."""
    assert classificar_token(gerar_token()) == "expirado"


def test_token_dentro_da_janela_e_ok():
    assert classificar_token(_token(5)) == "ok"


def test_token_velho_demais_expira_sem_virar_invalido():
    """Aba aberta 2h: assinatura boa, janela estourada — é usuário lento, não bot."""
    assert classificar_token(_token(7200)) == "expirado"


@pytest.mark.parametrize(
    "token",
    [None, "", "sem-ponto", "abc.def", f"{int(time.time())}.assinatura-errada"],
)
def test_token_forjado_ou_malformado_e_invalido(token):
    assert classificar_token(token) == "invalido"


def test_token_de_outra_chave_e_invalido():
    """Assinar com outra chave (bot chutando) não passa."""
    ts = str(int(time.time()) - 5)
    sig = hmac.new(b"chave-do-atacante", ts.encode(), hashlib.sha256).hexdigest()
    assert classificar_token(f"{ts}.{sig}") == "invalido"


# --- Portão -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_honeypot_preenchido_descarta_no_contato():
    r = await avaliar_envio(POL_CONTATO, "1.1.1.1", honeypot="x", token=_token(5), humano="true")
    assert r.veredito == "descartado"
    assert r.motivos == ("honeypot",)


@pytest.mark.asyncio
async def test_honeypot_preenchido_bloqueia_na_adocao():
    """Mesma camada, veredito oposto: a política é o que muda, não o código."""
    r = await avaliar_envio(POL_ADOCAO, "1.1.1.2", honeypot="x", token=_token(5), humano="true")
    assert r.veredito == "bloqueado"


@pytest.mark.asyncio
async def test_token_forjado_descarta_no_contato():
    r = await avaliar_envio(POL_CONTATO, "1.1.1.3", token="lixo", humano="true")
    assert r.veredito == "descartado"
    assert r.motivos == ("token_invalido",)


@pytest.mark.asyncio
async def test_token_expirado_vira_suspeita_no_contato():
    """Mensagem de usuário lento não se perde: passa marcada."""
    r = await avaliar_envio(POL_CONTATO, "1.1.1.4", token=_token(7200), humano="true")
    assert r.veredito == "aceito"
    assert r.motivos == ("token_expirado",)


@pytest.mark.asyncio
async def test_token_expirado_bloqueia_na_adocao():
    r = await avaliar_envio(POL_ADOCAO, "1.1.1.5", token=_token(7200), humano="true")
    assert r.veredito == "bloqueado"
    assert r.motivos == ("token_expirado",)


@pytest.mark.asyncio
async def test_sinais_fracos_se_acumulam_quando_a_politica_so_marca():
    r = await avaliar_envio(POL_CONTATO, "1.1.1.6", token=_token(7200), humano=None)
    assert r.veredito == "aceito"
    assert r.motivos == ("token_expirado", "humano")


@pytest.mark.asyncio
async def test_sinal_forte_so_marca_quando_a_politica_nao_pode_perder_mensagem():
    """`sinal_forte="suspeito"` não interrompe: o envio segue, marcado.

    É o contato. Descartar por honeypot ou token forjado apagava mensagem real
    em silêncio — bastava a ADMIN_API_KEY girar com o formulário aberto.
    """
    r = await avaliar_envio(POL_SO_MARCA, "1.1.2.1", honeypot="x", token="lixo")
    assert r.veredito == "aceito"
    assert r.motivos == ("honeypot", "token_invalido")


@pytest.mark.asyncio
async def test_cloudflare_inacessivel_falha_aberto_ou_fechado_conforme_a_politica(monkeypatch):
    """Indisponibilidade da Cloudflare não pode ter o mesmo peso nos dois formulários.

    Quem só marca (contato) não tem ninguém na tela para reenviar, então falha
    aberto. Quem bloqueia (adoção) mantém a porta fechada — o autor está no
    formulário e recebe um erro honesto.
    """
    from types import SimpleNamespace

    # Secret configurado: sem ele a verificação é pulada e nem chega na rede.
    monkeypatch.setattr(
        "app.services.envio_publico.get_settings",
        lambda: SimpleNamespace(turnstile_secret_key="secret-de-teste"),
    )

    async def _sem_registro(*_args, **_kwargs):
        return None

    async def _explode(*_args, **_kwargs):
        raise RuntimeError("cloudflare fora do ar")

    monkeypatch.setattr("app.services.envio_publico.registrar_erro", _sem_registro)
    monkeypatch.setattr("httpx.AsyncClient.post", _explode)

    assert await verificar_turnstile("token-qualquer", "1.1.3.1", falha_aberto=True) is True
    assert await verificar_turnstile("token-qualquer", "1.1.3.2", falha_aberto=False) is False


@pytest.mark.asyncio
async def test_politica_sem_token_janela_ignora_formulario_velho():
    """Sem a camada da janela, token antigo com assinatura boa passa limpo."""
    r = await avaliar_envio(POL_SO_MARCA, "1.1.2.2", token=_token(7200))
    assert r == type(r)("aceito", ())


@pytest.mark.asyncio
async def test_envio_limpo_e_aceito_sem_motivos():
    r = await avaliar_envio(POL_CONTATO, "1.1.1.7", honeypot="", token=_token(5), humano="true")
    assert r == type(r)("aceito", ())


@pytest.mark.asyncio
async def test_rate_limit_estourado_devolve_limitado():
    ip = "9.9.9.9"
    for _ in range(POL_CONTATO.limite):
        r = await avaliar_envio(POL_CONTATO, ip, token=_token(5), humano="true")
        assert r.veredito == "aceito"
        registrar_tentativa(POL_CONTATO, ip)

    estourado = await avaliar_envio(POL_CONTATO, ip, token=_token(5), humano="true")
    assert estourado.veredito == "limitado"
    assert estourado.motivos == ("limite",)


@pytest.mark.asyncio
async def test_rate_limit_nao_vaza_entre_escopos():
    """Estourar o contato não pode bloquear a adoção do mesmo IP."""
    ip = "9.9.9.8"
    for _ in range(POL_CONTATO.limite):
        registrar_tentativa(POL_CONTATO, ip)

    assert (await avaliar_envio(POL_CONTATO, ip, token=_token(5), humano="true")).veredito == (
        "limitado"
    )
    assert (await avaliar_envio(POL_ADOCAO, ip, token=_token(5), humano="true")).veredito == (
        "aceito"
    )


@pytest.mark.asyncio
async def test_sinal_forte_vence_o_rate_limit():
    """Honeypot é avaliado antes do limite — o bot recebe o falso sucesso de sempre."""
    ip = "9.9.9.7"
    for _ in range(POL_CONTATO.limite):
        registrar_tentativa(POL_CONTATO, ip)

    r = await avaliar_envio(POL_CONTATO, ip, honeypot="x", token=_token(5), humano="true")
    assert r.veredito == "descartado"


@pytest.mark.asyncio
async def test_politica_sem_camadas_so_aplica_o_freio_por_ip():
    """É o caso do reporte de problema: nem token, nem honeypot, nem checkbox."""
    politica = PoliticaEnvio(escopo="teste-problema", limite=1, janela=600)
    assert (await avaliar_envio(politica, "8.8.8.8")).veredito == "aceito"
    registrar_tentativa(politica, "8.8.8.8")
    assert (await avaliar_envio(politica, "8.8.8.8")).veredito == "limitado"


# --- Imagens ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("dados", "esperado"),
    [(JPEG, "jpg"), (PNG, "png"), (WEBP, "webp")],
)
def test_magic_bytes_reconhecidos(dados, esperado):
    assert checar_imagem(dados, POL_CONTATO) == (esperado, None)


@pytest.mark.parametrize(
    "dados",
    [
        b"",
        b"GIF89a" + b"\x00" * 20,  # gif não está em nenhuma política
        b"%PDF-1.4" + b"\x00" * 20,  # pdf renomeado para .jpg
        b"<?php system($_GET[0]); ?>",  # webshell com extensão de imagem
        b"\xff\xd8" + b"\x00" * 20,  # magic de JPEG truncado
    ],
)
def test_magic_bytes_invalidos_sao_recusados(dados):
    assert checar_imagem(dados, POL_CONTATO) == (None, "formato")


def test_formato_valido_fora_da_politica_e_recusado():
    """AVIF é imagem de verdade, mas só a adoção aceita — a política é que decide."""
    assert checar_imagem(AVIF, POL_ADOCAO) == ("avif", None)
    assert checar_imagem(AVIF, POL_CONTATO) == (None, "formato")


def test_imagem_grande_demais_e_recusada_antes_do_formato():
    """O motivo precisa ser 'grande' mesmo com magic bytes válidos."""
    gigante = b"\xff\xd8\xff" + b"\x00" * POL_CONTATO.imagem_max_bytes
    assert checar_imagem(gigante, POL_CONTATO) == (None, "grande")


# --- Texto ------------------------------------------------------------------


def test_sanitizar_remove_tags_sem_escapar():
    assert sanitizar_texto("  <script>alert(1)</script>Oi  ") == "alert(1)Oi"
    assert sanitizar_texto("<b>Rex</b>") == "Rex"
    # Não escapa: o autoescape do Jinja faz isso na renderização. Escapar aqui
    # guardaria "&amp;" no banco e o admin leria a entidade crua na tela.
    assert sanitizar_texto("Ida & volta") == "Ida & volta"
    assert sanitizar_texto("a < b") == "a < b"


def test_somente_digitos_limpa_a_mascara_do_telefone():
    assert somente_digitos("(32) 99999-1234") == "32999991234"


def _com_secret(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        "app.services.envio_publico.get_settings",
        lambda: SimpleNamespace(turnstile_secret_key="secret-de-teste"),
    )
    registros: list[tuple] = []

    async def _registra(*args, **kwargs):
        registros.append((args, kwargs))

    monkeypatch.setattr("app.services.envio_publico.registrar_erro", _registra)
    return registros


@pytest.mark.asyncio
async def test_token_ausente_por_sitekey_invalida_loga_e_vai_para_o_admin(monkeypatch, caplog):
    """Widget que falhou com 400020 (sitekey inválida) reprova todo envio.

    Foi o caso de out–nov/2026: todo recado caía como suspeito e nada dizia por
    quê. Agora o motivo vai para o log e o defeito de configuração, para o
    painel de erros.
    """
    registros = _com_secret(monkeypatch)
    with caplog.at_level("WARNING", logger="app.services.envio_publico"):
        ok = await verificar_turnstile(None, "1.1.4.1", erro_cliente="400020")
    assert ok is False
    assert "token ausente" in caplog.text and "400020" in caplog.text
    assert len(registros) == 1
    assert "400020" in registros[0][1]["detalhes"]


@pytest.mark.asyncio
async def test_token_ausente_sem_erro_do_widget_so_loga(monkeypatch, caplog):
    """Bot que nem rodou JS: reprova e loga, mas não é defeito nosso."""
    registros = _com_secret(monkeypatch)
    with caplog.at_level("WARNING", logger="app.services.envio_publico"):
        ok = await verificar_turnstile("", "1.1.4.2", erro_cliente="")
    assert ok is False
    assert "erro do widget: nenhum" in caplog.text
    assert registros == []


@pytest.mark.asyncio
async def test_token_recusado_loga_os_error_codes_da_cloudflare(monkeypatch, caplog):
    registros = _com_secret(monkeypatch)

    class _Resp:
        def json(self):
            return {
                "success": False,
                "error-codes": ["timeout-or-duplicate"],
                "hostname": "usebusao.com",
            }

    async def _post(*_args, **_kwargs):
        return _Resp()

    monkeypatch.setattr("httpx.AsyncClient.post", _post)
    with caplog.at_level("WARNING", logger="app.services.envio_publico"):
        ok = await verificar_turnstile("tok", "1.1.4.3")
    assert ok is False
    assert "timeout-or-duplicate" in caplog.text and "usebusao.com" in caplog.text
    assert registros == []


@pytest.mark.asyncio
async def test_secret_recusado_vai_para_o_admin(monkeypatch):
    registros = _com_secret(monkeypatch)

    class _Resp:
        def json(self):
            return {"success": False, "error-codes": ["invalid-input-secret"]}

    async def _post(*_args, **_kwargs):
        return _Resp()

    monkeypatch.setattr("httpx.AsyncClient.post", _post)
    assert await verificar_turnstile("tok", "1.1.4.4") is False
    assert len(registros) == 1
