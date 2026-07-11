"""Testes da página de erros da aplicação no painel admin."""

from __future__ import annotations

import pytest

from app.models import ErroApp


@pytest.mark.integration
@pytest.mark.asyncio
async def test_erros_admin_lista_resolve_e_indicador(
    app_client, admin_cookie, integration_db_session
):
    """Erro registrado aparece na página e no indicador; resolver o remove dos abertos."""
    erro = ErroApp(
        contexto="contato",
        mensagem="Envio bloqueado pela verificação anti-robô (Turnstile)",
        detalhes="ip=1.2.3.4",
    )
    integration_db_session.add(erro)
    await integration_db_session.commit()

    # Indicador do menu reflete o erro aberto.
    ind = await app_client.get("/adoado/api/sidebar-indicators", cookies=admin_cookie)
    assert ind.status_code == 200
    assert ind.json()["erros_abertos"] >= 1

    # Página lista o erro.
    page = await app_client.get("/adoado/erros", cookies=admin_cookie)
    assert page.status_code == 200
    assert "Turnstile" in page.text

    # Resolver marca como resolvido.
    resolv = await app_client.post(
        f"/adoado/erros/{erro.id}/resolver",
        cookies=admin_cookie,
        headers={"x-requested-with": "XMLHttpRequest"},
    )
    assert resolv.status_code == 200

    # Agora não há mais abertos, e o resolvido aparece na visão de resolvidos.
    ind2 = await app_client.get("/adoado/api/sidebar-indicators", cookies=admin_cookie)
    assert ind2.json()["erros_abertos"] == 0

    resolvidos = await app_client.get("/adoado/erros?mostrar=resolvidos", cookies=admin_cookie)
    assert "Turnstile" in resolvidos.text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_erros_admin_exige_autenticacao(app_client):
    """Sem cookie de admin, a página de erros redireciona para o login."""
    resp = await app_client.get("/adoado/erros", follow_redirects=False)
    assert resp.status_code in (302, 303, 307)
    assert "/adoado/login" in resp.headers.get("location", "")
