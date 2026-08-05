from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models import Recado
from app.utils.timeutils import utcnow
from tests.factories import make_empresa, make_log_execucao, make_problema, make_recado, make_rota


@pytest.mark.integration
@pytest.mark.asyncio
async def test_logs_filtro_empresa_vazio_nao_retorna_422(app_client):
    """Filtro de empresa vazio não deve quebrar validação de query."""
    response = await app_client.get("/adoado/logs?empresa_id=", follow_redirects=False)
    assert response.status_code in (303, 401)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_logs_filtros_combinados_nao_quebram_validacao(app_client):
    """Combinação de filtros em logs deve cair em auth, nunca 422."""
    response = await app_client.get(
        "/adoado/logs?empresa_id=&status=success&days=7&only_with_changes=1",
        follow_redirects=False,
    )
    assert response.status_code in (303, 401)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_mudancas_page_existe_e_exige_auth(app_client):
    """Página de revisão de mudanças deve existir e exigir autenticação."""
    response = await app_client.get("/adoado/mudancas", follow_redirects=False)
    assert response.status_code in (303, 401)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_admin_root_nao_entra_em_loop_de_redirect(app_client):
    """`/adoado` deve redirecionar uma vez e parar no login/dashboard."""
    first = await app_client.get("/adoado", follow_redirects=False)
    assert first.status_code in (303, 307)
    assert first.headers.get("location", "").endswith("/adoado/")

    second = await app_client.get("/adoado/", follow_redirects=False)
    assert second.status_code in (303, 401)
    # Garante que não voltou para /adoado (evita loop 307<->301).
    assert not second.headers.get("location", "").endswith("/adoado")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_admin_login_com_slash_canoniza_sem_loop(app_client):
    """Subrota do admin com barra final deve canonizar para URL sem barra."""
    response = await app_client.get("/adoado/login/", follow_redirects=False)
    assert response.status_code == 301
    assert response.headers.get("location", "").endswith("/adoado/login")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_export_logs_com_filtros_nao_retorna_422_sem_auth(app_client):
    """Export com filtros deve responder auth, sem quebrar parsing da query."""
    response = await app_client.get(
        "/adoado/api/logs/export?format=csv&days=7&empresa_id=&only_with_changes=1",
        follow_redirects=False,
    )
    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_empresas_list_existe_e_exige_auth(app_client):
    """Endpoint das ações rápidas deve existir e exigir autenticação."""
    response = await app_client.get("/adoado/api/empresas/list", follow_redirects=False)
    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_sidebar_indicators_existe_e_exige_auth(app_client):
    """Endpoint de indicadores do menu lateral deve exigir autenticação."""
    response = await app_client.get("/adoado/api/sidebar-indicators", follow_redirects=False)
    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_sidebar_indicators_retorna_contadores_com_auth(app_client, admin_cookie):
    """Endpoint de indicadores deve retornar estrutura de contadores."""
    response = await app_client.get(
        "/adoado/api/sidebar-indicators",
        cookies=admin_cookie,
        follow_redirects=False,
    )
    assert response.status_code == 200
    data = response.json()
    assert "avisos_pendentes" in data
    assert "recados_nao_lidos" in data
    assert isinstance(data["avisos_pendentes"], int)
    assert isinstance(data["recados_nao_lidos"], int)


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_sidebar_indicators_refletem_pendencias(
    app_client, admin_cookie, integration_db_session
):
    """Indicadores devem refletir avisos pendentes e recados não lidos."""
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Indicadores", slug="empresa-ind"
    )
    rota = await make_rota(
        integration_db_session, empresa_id=empresa.id, numero="301", nome="Linha Indicador"
    )
    await make_problema(integration_db_session, rota_id=rota.id, resolvido=False)
    await make_recado(integration_db_session, nome="Recado Novo", mensagem="Oi", lido=False)

    response = await app_client.get("/adoado/api/sidebar-indicators", cookies=admin_cookie)
    assert response.status_code == 200
    data = response.json()
    assert data["avisos_pendentes"] >= 1
    assert data["recados_nao_lidos"] >= 1


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_logs_page_com_auth_exibe_filtros_e_export(
    app_client, admin_cookie, integration_db_session
):
    """Página de logs deve abrir autenticada com filtros e export funcional."""
    empresa = await make_empresa(integration_db_session, nome="Empresa Logs", slug="empresa-logs")
    await make_log_execucao(
        integration_db_session,
        empresa_id=empresa.id,
        status="success",
        operacao="scraping",
        rotas_atualizadas=2,
        horarios_atualizados=5,
    )

    page = await app_client.get(
        "/adoado/logs?empresa_id=&status=success&days=7&only_with_changes=1",
        cookies=admin_cookie,
    )
    assert page.status_code == 200
    assert "Logs do Sistema" in page.text
    assert "Somente execuções com alteração de dados" in page.text

    export = await app_client.get(
        "/adoado/api/logs/export?format=csv&days=7&status=success&only_with_changes=1",
        cookies=admin_cookie,
    )
    assert export.status_code == 200
    assert "rotas_atualizadas" in export.text
    assert "horarios_atualizados" in export.text


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_recado_ler_excluir_atualiza_estado(app_client, admin_cookie, integration_db_session):
    """Fluxo de recados deve permitir marcar como lido e excluir."""
    recado = await make_recado(
        integration_db_session,
        nome="Recado Fluxo",
        mensagem="Teste do fluxo",
        lido=False,
        arquivado=False,
    )

    mark = await app_client.post(
        f"/adoado/recados/{recado.id}/ler",
        cookies=admin_cookie,
        headers={"Accept": "application/json"},
    )
    assert mark.status_code == 200
    assert mark.json()["success"] is True

    after_mark = (
        await integration_db_session.execute(select(Recado.lido).where(Recado.id == recado.id))
    ).scalar_one()
    assert after_mark is True

    delete = await app_client.post(
        f"/adoado/recados/{recado.id}/excluir",
        cookies=admin_cookie,
        headers={"Accept": "application/json"},
    )
    assert delete.status_code == 200
    assert delete.json()["success"] is True

    total = (
        await integration_db_session.execute(
            select(func.count(Recado.id)).where(Recado.id == recado.id)
        )
    ).scalar_one()
    assert total == 0


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_mudancas_page_com_auth_renderiza(app_client, admin_cookie):
    """Página de mudanças deve renderizar no menu/admin autenticado."""
    response = await app_client.get("/adoado/mudancas", cookies=admin_cookie)
    assert response.status_code == 200
    assert "Revisão de Mudanças" in response.text


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_dashboard_mostra_execucao_com_falha_como_alerta(
    app_client, admin_cookie, integration_db_session
):
    """O painel "Alertas de Sync" agora lê LogExecucao (SyncLog não existe mais).

    A falha aparece duas vezes (alerta + tabela de execuções) e o sucesso só uma,
    o que prova que o painel de alertas filtra por status.
    """
    empresa = await make_empresa(integration_db_session, nome="Viação Alerta", slug="viacao-alerta")
    await make_log_execucao(
        integration_db_session,
        empresa_id=empresa.id,
        status="error",
        detalhes="PDF fora do ar",
    )
    await make_log_execucao(
        integration_db_session,
        empresa_id=empresa.id,
        status="success",
        detalhes="Scraping tranquilo",
    )

    response = await app_client.get("/adoado/", cookies=admin_cookie)
    assert response.status_code == 200
    assert "Alertas de Sync" in response.text
    assert response.text.count("PDF fora do ar") == 2
    assert response.text.count("Scraping tranquilo") == 1


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_dashboard_nao_alerta_falha_antiga(app_client, admin_cookie, integration_db_session):
    """Falha fora da janela de 7 dias não pode virar alerta atual.

    Sem a janela, os erros de fevereiro/2026 ficaram meses no painel parecendo
    recém-acontecidos. A falha antiga deve sair só uma vez — na tabela de últimas
    execuções —, nunca duas (que é o que a presença no alerta somaria).
    """
    empresa = await make_empresa(integration_db_session, nome="Viação Antiga", slug="viacao-antiga")
    await make_log_execucao(
        integration_db_session,
        empresa_id=empresa.id,
        status="error",
        detalhes="Erro de fevereiro",
        timestamp=utcnow() - timedelta(days=30),
    )

    response = await app_client.get("/adoado/", cookies=admin_cookie)
    assert response.status_code == 200
    assert response.text.count("Erro de fevereiro") == 1
    assert "System OK." in response.text


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_logs_exibem_hora_local_e_nao_utc(app_client, admin_cookie, integration_db_session):
    """A página deve mostrar a hora da cidade, não o UTC cru do banco.

    Garante que o filtro `hora_local` está de fato registrado no ambiente Jinja
    do admin — sem ele a página renderiza 3h adiantada, que foi o defeito.
    """
    # Ontem às 19:01 UTC: dentro da janela da página e longe da virada do dia,
    # então o esperado é a mesma data com 16:01 (São Paulo não usa mais horário
    # de verão desde 2019, o deslocamento é fixo em 3h).
    gravado = (utcnow() - timedelta(days=1)).replace(hour=19, minute=1, second=13, microsecond=0)
    hora_local = (gravado - timedelta(hours=3)).strftime("%d/%m %H:%M")
    hora_utc = gravado.strftime("%d/%m %H:%M")

    empresa = await make_empresa(integration_db_session, nome="Viação Fuso", slug="viacao-fuso")
    await make_log_execucao(
        integration_db_session,
        empresa_id=empresa.id,
        status="success",
        detalhes="Execução com hora conhecida",
        timestamp=gravado,
    )

    response = await app_client.get("/adoado/logs?days=7", cookies=admin_cookie)
    assert response.status_code == 200
    assert hora_local in response.text
    assert hora_utc not in response.text
