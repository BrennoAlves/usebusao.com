"""Testes de fluxo das páginas públicas."""

from __future__ import annotations

import hashlib
from datetime import date, time, timedelta

import pytest
from sqlalchemy import func, select

from app.models import Recado
from app.utils.timeutils import utcnow
from tests.factories import (
    make_empresa,
    make_evento,
    make_horario,
    make_horario_especial,
    make_mudanca_horario,
    make_rota,
)


def _make_antispam_fields() -> dict[str, str]:
    """Gera campos anti-spam válidos para testes do formulário de contato.

    Cria um token com timestamp 5 segundos no passado para satisfazer
    o requisito mínimo de tempo sem precisar de sleep.
    """
    import hmac as _hmac
    import time as _time

    from app.routers.pages import _get_antispam_key

    ts = str(int(_time.time()) - 5)  # 5s atrás → passa o mínimo de 3s
    sig = _hmac.new(_get_antispam_key().encode(), ts.encode(), hashlib.sha256).hexdigest()
    token = f"{ts}.{sig}"
    # Turnstile é pulado nos testes (TURNSTILE_SECRET_KEY vazio em _verify_turnstile).
    return {"fts": token}


@pytest.mark.integration
@pytest.mark.smoke
@pytest.mark.asyncio
async def test_home_sem_evento_renderiza_rotas(app_client, integration_db_session):
    """Home deve renderizar normalmente mesmo sem evento ativo."""
    empresa = await make_empresa(integration_db_session, nome="Empresa Home", slug="empresa-home")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="120",
        nome="Centro / Colônia",
    )
    await make_horario(integration_db_session, rota_id=rota.id, hora=time(7, 30))

    response = await app_client.get("/")
    assert response.status_code == 200
    assert "120" in response.text
    assert "Centro / Colônia" in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_home_nao_renderiza_link_vazio_de_rota(app_client, integration_db_session):
    """Home não deve renderizar href '/rota/' sem slug."""
    empresa = await make_empresa(integration_db_session, nome="Empresa Link", slug="empresa-link")
    await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="121",
        nome="Linha Sem Link Vazio",
    )

    response = await app_client.get("/")
    assert response.status_code == 200
    assert 'href="/rota/"' not in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_home_evento_pre_inicio_aparece_com_alerta(app_client, integration_db_session):
    """Evento dentro da janela de 24h antes do início deve aparecer como pré-evento na home."""
    empresa = await make_empresa(integration_db_session, nome="Empresa Pré", slug="empresa-pre")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="130",
        nome="Linha Pré Evento",
        origem="Terminal",
        destino="Bairro",
    )

    amanha = date.today() + timedelta(days=1)
    evento = await make_evento(
        integration_db_session,
        nome="Carnaval Teste Pré",
        tema="carnaval",
        data_inicio=amanha,
        data_fim=amanha + timedelta(days=2),
        ativo=True,
    )
    await make_horario_especial(
        integration_db_session,
        evento_id=evento.id,
        rota_id=rota.id,
        hora=time(6, 50),
        observacao=f"Saída {rota.origem}",
    )

    response = await app_client.get("/")
    assert response.status_code == 200
    assert "Carnaval Teste Pré" in response.text
    assert "começa em" in response.text
    assert amanha.strftime("%d/%m/%Y") in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_home_evento_ativo_aparece_com_alerta_ativo(app_client, integration_db_session):
    """Evento ativo deve aparecer com mensagem de impacto na home."""
    empresa = await make_empresa(integration_db_session, nome="Empresa Ativa", slug="empresa-ativa")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="131",
        nome="Linha Evento Ativo",
        origem="Centro",
        destino="Parque",
    )

    hoje = date.today()
    evento = await make_evento(
        integration_db_session,
        nome="Carnaval Teste Ativo",
        tema="carnaval",
        data_inicio=hoje - timedelta(days=1),
        data_fim=hoje + timedelta(days=1),
        ativo=True,
    )
    await make_horario_especial(
        integration_db_session,
        evento_id=evento.id,
        rota_id=rota.id,
        hora=time(8, 15),
        observacao=f"Saída {rota.origem}",
    )

    response = await app_client.get("/")
    assert response.status_code == 200
    assert "Carnaval Teste Ativo" in response.text
    assert "Estamos com" in response.text
    assert "ajuste temporário de horários" in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rota_exibe_quadro_de_horario_especial(app_client, integration_db_session):
    """Página da rota deve exibir quadro especial quando evento está ativo/pré-ativo."""
    empresa = await make_empresa(integration_db_session, nome="Empresa Rota", slug="empresa-rota")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="140",
        nome="Linha Especial",
        origem="Rodoviária",
        destino="Centro",
        observacoes="PR: Passa no Parque Real",
    )
    await make_horario(
        integration_db_session,
        rota_id=rota.id,
        dia_semana=0,
        hora=time(6, 0),
        observacao=f"Saída {rota.origem}",
    )

    hoje = date.today()
    evento = await make_evento(
        integration_db_session,
        nome="Evento da Rota",
        tema="carnaval",
        data_inicio=hoje,
        data_fim=hoje + timedelta(days=1),
        ativo=True,
    )
    await make_horario_especial(
        integration_db_session,
        evento_id=evento.id,
        rota_id=rota.id,
        hora=time(7, 10),
        observacao=f"Saída {rota.origem}",
        nota="PR",
    )

    response = await app_client.get(f"/rota/{rota.id}", follow_redirects=True)
    assert response.status_code == 200
    assert "Horário Especial" in response.text
    assert "Evento da Rota" in response.text
    assert "07:10" in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_mudanca_recente_exibe_data_no_fuso_da_cidade(app_client, integration_db_session):
    """A data da mudança é UTC naive no banco; a página anuncia o dia local.

    Disparo manual do scraping depois das 21h local já virou o dia em UTC —
    sem conversão a página anunciava a mudança com a data de amanhã.
    """
    empresa = await make_empresa(integration_db_session, nome="Empresa Fuso", slug="empresa-fuso")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="150",
        nome="Linha Fuso",
        slug="150-linha-fuso",
    )
    await make_horario(integration_db_session, rota_id=rota.id, hora=time(6, 0))

    # 01:30 UTC de dez dias atrás: local é o dia anterior às 22:30, e a janela
    # da página (60 dias) ainda pega. Data longe de hoje para não colidir com a
    # "última atualização" renderizada no rodapé da mesma página.
    gravado = (utcnow() - timedelta(days=10)).replace(hour=1, minute=30, second=0, microsecond=0)
    await make_mudanca_horario(
        integration_db_session,
        rota_id=rota.id,
        hora_nova="08:00",
        data=gravado,
    )

    response = await app_client.get(f"/rota/{rota.id}", follow_redirects=True)
    assert response.status_code == 200
    assert "Nova saída às 08:00" in response.text
    assert (gravado - timedelta(hours=3)).strftime("%d/%m") in response.text
    assert gravado.strftime("%d/%m") not in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_honeypot_salva_marcado_em_vez_de_sumir(app_client, integration_db_session):
    """Nem o honeypot descarta: no contato todo sinal só marca.

    Descartar dependia de o campo escondido ser prova de bot — e extensão de
    navegador ou gerenciador de senha preenche campo escondido. A um recado por
    mês, guardar spam custa menos que apagar mensagem de gente.
    """
    response = await app_client.post(
        "/contato",
        data={
            "nome": "Bot",
            "email": "bot@example.com",
            "mensagem": "Spam",
            "honeypot_field": "preenchido",
        },
    )
    assert response.status_code == 200
    assert "Mensagem enviada" in response.text

    recado = (await integration_db_session.execute(select(Recado))).scalar_one()
    assert recado.suspeito is True
    assert "campo escondido" in (recado.motivo_suspeita or "")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_com_sinal_forte_guarda_o_texto_mas_nao_o_anexo(
    app_client, integration_db_session
):
    """Sinal forte não perde a mensagem, mas o anexo não vai para o disco.

    A rotação da pasta apaga da imagem mais antiga para a mais nova. Deixar bot
    gravar 5MB por envio empurraria para fora justamente as fotos que usuários
    reais anexaram semanas antes.
    """
    jpeg = b"\xff\xd8\xff" + b"\x00" * 200

    response = await app_client.post(
        "/contato",
        data={
            "nome": "Bot",
            "email": "bot@example.com",
            "mensagem": "Spam com foto",
            "honeypot_field": "preenchido",
        },
        files={"imagem": ("spam.jpg", jpeg, "image/jpeg")},
    )
    assert response.status_code == 200

    recado = (await integration_db_session.execute(select(Recado))).scalar_one()
    assert recado.mensagem == "Spam com foto"  # o texto fica
    assert recado.imagem_path is None  # o anexo, não


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_corta_campos_no_tamanho_das_colunas(app_client, integration_db_session):
    """Nome e mensagem entram no tamanho que a coluna promete.

    O SQLite não impõe VARCHAR: sem o corte, um envio de 100KB entra inteiro e
    só estoura o dia em que o banco for PostgreSQL.
    """
    response = await app_client.post(
        "/contato",
        data={
            "nome": "N" * 5000,
            "email": "e@example.com",
            "mensagem": "M" * 100_000,
            "honeypot_field": "",
            **_make_antispam_fields(),
        },
    )
    assert response.status_code == 200

    recado = (await integration_db_session.execute(select(Recado))).scalar_one()
    assert len(recado.nome) == 100
    assert len(recado.mensagem) == 2000


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_sem_token_nenhum_salva_marcado(app_client, integration_db_session):
    """Envio sem `fts` — o caso de quem estava com o formulário aberto quando a
    ADMIN_API_KEY girou. Antes sumia em silêncio com falso sucesso."""
    response = await app_client.post(
        "/contato",
        data={
            "nome": "Usuário",
            "email": "u@example.com",
            "mensagem": "Token do formulário morreu antes do envio",
            "honeypot_field": "",
        },
    )
    assert response.status_code == 200
    assert "Mensagem enviada" in response.text

    recado = (await integration_db_session.execute(select(Recado))).scalar_one()
    assert recado.mensagem == "Token do formulário morreu antes do envio"
    assert recado.suspeito is True
    assert "token válido" in (recado.motivo_suspeita or "")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_suspeito_tambem_notifica(app_client, integration_db_session, monkeypatch):
    """Marcar não pode virar silenciar.

    Suspeito que não notifica é bloqueio com passos extras: a mensagem existe no
    banco e só aparece se alguém lembrar de abrir o painel. Vai como uma linha
    curta, sem o corpo — dá para triar sem levar spam no telefone.
    """
    enviadas: list[str] = []

    async def _fake_notificar(mensagem, projeto="usebusao", imagem_url=None):
        enviadas.append(mensagem)

    monkeypatch.setattr("app.routers.pages.notificar_cc", _fake_notificar)

    response = await app_client.post(
        "/contato",
        data={
            "nome": "Talvez Bot",
            "email": "duvida@example.com",
            "mensagem": "GANHE 1500 POR DIA https://exemplo.invalido/x",
            "honeypot_field": "preenchido",
        },
    )
    assert response.status_code == 200

    recado = (await integration_db_session.execute(select(Recado))).scalar_one()
    assert recado.suspeito is True

    assert len(enviadas) == 1
    assert "suspeito" in enviadas[0]
    assert "Talvez Bot" in enviadas[0]
    # O corpo do spam não vai junto.
    assert "GANHE 1500" not in enviadas[0]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_token_expirado_nao_marca_mais(app_client, integration_db_session):
    """Quem demora a escrever passa limpo.

    A janela do token nunca acusou um spam sozinha nos 11 guardados nos backups,
    e é o que mais ameaça mensagem real: escrever devagar, com foto anexa, e
    estourar os 30 minutos. Deixou de marcar.
    """
    import hmac as _hmac
    import time as _time

    from app.routers.pages import _get_antispam_key

    # Assinatura válida, mas timestamp muito no passado → fora da janela (expirado).
    ts = str(int(_time.time()) - 4000)  # > 1800s
    sig = _hmac.new(_get_antispam_key().encode(), ts.encode(), hashlib.sha256).hexdigest()

    response = await app_client.post(
        "/contato",
        data={
            "nome": "Usuário Lento",
            "email": "lento@example.com",
            "mensagem": "Deixei a aba aberta muito tempo antes de enviar",
            "honeypot_field": "",
            "fts": f"{ts}.{sig}",
        },
    )
    assert response.status_code == 200
    assert "Mensagem enviada" in response.text

    recado = (await integration_db_session.execute(select(Recado))).scalar_one()
    assert recado.mensagem == "Deixei a aba aberta muito tempo antes de enviar"
    assert recado.suspeito is False
    assert recado.motivo_suspeita is None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_contato_aplica_rate_limit_por_ip(app_client, integration_db_session):
    """Rate limit (folgado) só bloqueia após várias mensagens seguidas do mesmo IP."""
    from app.routers.pages import CONTACT_MAX_ATTEMPTS

    # Envia até o limite — todas devem salvar.
    for i in range(CONTACT_MAX_ATTEMPTS):
        resp = await app_client.post(
            "/contato",
            data={
                "nome": "Usuário Real",
                "email": "real@example.com",
                "mensagem": f"Mensagem {i}",
                "honeypot_field": "",
                "is_human": "true",
                **_make_antispam_fields(),
            },
        )
        assert "Mensagem enviada" in resp.text

    # A próxima estoura o limite e é bloqueada com mensagem honesta.
    excedente = await app_client.post(
        "/contato",
        data={
            "nome": "Usuário Real",
            "email": "real@example.com",
            "mensagem": "Excedente",
            "honeypot_field": "",
            "is_human": "true",
            **_make_antispam_fields(),
        },
    )
    assert "Aguarde alguns minutos" in excedente.text

    total = (await integration_db_session.execute(select(func.count(Recado.id)))).scalar_one()
    assert total == CONTACT_MAX_ATTEMPTS


@pytest.mark.integration
@pytest.mark.asyncio
async def test_empresa_e_rotas_publicas_renderizam(app_client, integration_db_session):
    """A lista /rotas (com e sem filtro por viação) deve renderizar com dados."""
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Pública", slug="empresa-publica"
    )
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="150",
        nome="Linha Pública",
    )
    await make_horario(
        integration_db_session,
        rota_id=rota.id,
        dia_semana=2,
        hora=time(10, 40),
        observacao="Saída Centro",
    )

    page_filtrada = await app_client.get(f"/rotas?viacao={empresa.slug}")
    assert page_filtrada.status_code == 200
    assert "Linha Pública" in page_filtrada.text

    page_rotas = await app_client.get("/rotas")
    assert page_rotas.status_code == 200
    assert "150" in page_rotas.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_empresa_redireciona_para_rotas_filtradas(app_client, integration_db_session):
    """No redesign v2, /empresa/{slug} foi consolidada em /rotas?viacao={slug} (301)."""
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Slug Test", slug="empresa-slug-test"
    )
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="999",
        nome="Linha Slug Test",
    )
    await make_horario(integration_db_session, rota_id=rota.id, hora=time(9, 0))

    resp = await app_client.get(f"/empresa/{empresa.slug}", follow_redirects=False)
    assert resp.status_code == 301
    assert resp.headers["location"] == f"/rotas?viacao={empresa.slug}"

    # Seguindo o redirect, a lista de rotas mostra a rota da viação com link por slug.
    destino = await app_client.get(resp.headers["location"])
    assert destino.status_code == 200
    assert f"/rota/{rota.slug}" in destino.text
    # Garante que o ID numérico não está sendo usado como href
    assert f'/rota/{rota.id}"' not in resp.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_paginas_institucionais_renderizam(app_client):
    """Páginas institucionais consolidadas devem responder 200 e exibir seções-chave."""
    checks = {
        "/sobre": "ANDA DE BUSÃO",
        "/privacidade": "PRIVACIDADE",
    }

    for path, expected_text in checks.items():
        response = await app_client.get(path)
        assert response.status_code == 200
        assert expected_text in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rotas_institucionais_antigas_redirecionam_para_ancoras(app_client):
    """Rotas antigas devem redirecionar com 301 para âncoras nas páginas consolidadas."""
    checks = {
        "/metodologia": "/sobre",
        "/fontes": "/sobre",
        "/termos": "/privacidade#termos",
    }

    for path, location in checks.items():
        response = await app_client.get(path, follow_redirects=False)
        assert response.status_code == 301
        assert response.headers.get("location") == location


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rota_acessivel_via_slug(app_client, integration_db_session):
    """Página /rota/{slug} deve retornar 200 diretamente (sem redirect).

    Esse teste valida que o endpoint aceita slugs corretamente e que a rota
    pode ser acessada sem passar pelo fallback de ID numérico.
    """
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Slug Acesso", slug="empresa-slug-acesso"
    )
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="888",
        nome="Linha Acesso por Slug",
        origem="Centro",
        destino="Bairro",
    )
    await make_horario(
        integration_db_session, rota_id=rota.id, hora=time(7, 30), observacao="Saída Centro"
    )

    # Acesso direto via slug — não deve redirecionar, deve retornar 200
    resp = await app_client.get(f"/rota/{rota.slug}")
    assert resp.status_code == 200
    assert "Linha Acesso por Slug" in resp.text
    assert "888" in resp.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_dia_da_semana_de_hoje_vem_do_servidor(app_client, integration_db_session):
    """Regressão: "roda hoje" das saídas parciais usava o relógio do navegador.

    O período de hoje (``diaHoje``) já vinha do servidor, no fuso da cidade;
    com o dia da semana tirado do celular, os dois podiam discordar e as
    saídas "só seg e sex" ficavam apagadas numa sexta.
    """
    import json
    import re

    from app.utils.timeutils import agora_sp

    empresa = await make_empresa(integration_db_session, nome="Empresa Dia", slug="empresa-dia")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="151",
        nome="Linha Dia",
        slug="151-linha-dia",
    )
    await make_horario(integration_db_session, rota_id=rota.id, hora=time(6, 0))

    response = await app_client.get(f"/rota/{rota.id}", follow_redirects=True)
    assert response.status_code == 200
    meta = json.loads(
        re.search(r'<script type="application/json" id="rota-meta">(.*?)</script>', response.text)[
            1
        ]
    )
    assert meta["diaSemanaHoje"] == agora_sp().weekday()
    assert "getDay()" not in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_mudanca_recente_diz_de_onde_sai(app_client, integration_db_session):
    """A troca de lado aparece com o nome de cada ponta, não como sumiço + novidade."""
    from app.models import MudancaHorario

    empresa = await make_empresa(integration_db_session, nome="Empresa Lado", slug="empresa-lado-p")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="152",
        nome="Linha Lado",
        slug="152-linha-lado",
    )
    await make_horario(integration_db_session, rota_id=rota.id, hora=time(6, 0))
    await make_mudanca_horario(
        integration_db_session,
        rota_id=rota.id,
        tipo=MudancaHorario.TIPO_REMOCAO,
        dia_semana=5,
        hora_anterior="06:00",
        hora_nova=None,
        sentidos='["Saída de COLINAS DEL REI"]',
    )

    response = await app_client.get(f"/rota/{rota.id}", follow_redirects=True)
    assert "A saída das 06:00 de Colinas del Rei deixou de existir aos sábados." in response.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_votacao_do_redesign_saiu_do_ar(app_client):
    """A faixa "Curtiu do novo visual?" saiu da home, e o endpoint do voto junto.

    O resultado da votação continua no dashboard do admin; o banner de
    instalar o app (que reusa os botões) continua na página.
    """
    home = await app_client.get("/")
    assert home.status_code == 200
    assert 'id="banner-voto"' not in home.text
    assert "novo visual" not in home.text
    assert 'id="install-banner"' in home.text

    voto = await app_client.post("/api/voto-design", json={"gostou": True})
    assert voto.status_code in (404, 405)
