import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.routers.admin.dependencias import create_session


@pytest.mark.asyncio
async def test_logs_filtro_empresa_vazio_nao_retorna_422():
    """Filtro de empresa vazio não deve quebrar validação de query."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/adoado/logs?empresa_id=", follow_redirects=False)
    assert response.status_code in (303, 401)


@pytest.mark.asyncio
async def test_logs_filtros_combinados_nao_quebram_validacao():
    """Combinação de filtros em logs deve cair em auth, nunca 422."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get(
            "/adoado/logs?empresa_id=&status=success&days=7&only_with_changes=1",
            follow_redirects=False,
        )
    assert response.status_code in (303, 401)


@pytest.mark.asyncio
async def test_mudancas_page_existe_e_exige_auth():
    """Página de revisão de mudanças deve existir e exigir autenticação."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/adoado/mudancas", follow_redirects=False)
    assert response.status_code in (303, 401)


@pytest.mark.asyncio
async def test_export_logs_com_filtros_nao_retorna_422_sem_auth():
    """Export com filtros deve responder auth, sem quebrar parsing da query."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get(
            "/adoado/api/logs/export?format=csv&days=7&empresa_id=&only_with_changes=1",
            follow_redirects=False,
        )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_api_empresas_list_existe_e_exige_auth():
    """Endpoint das ações rápidas deve existir e exigir autenticação."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/adoado/api/empresas/list", follow_redirects=False)
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_api_sidebar_indicators_existe_e_exige_auth():
    """Endpoint de indicadores do menu lateral deve exigir autenticação."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/adoado/api/sidebar-indicators", follow_redirects=False)
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_api_sidebar_indicators_retorna_contadores_com_auth():
    """Endpoint de indicadores deve retornar estrutura de contadores."""
    token = create_session()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get(
            "/adoado/api/sidebar-indicators",
            cookies={"admin_token": token},
            follow_redirects=False,
        )
    assert response.status_code == 200
    data = response.json()
    assert "avisos_pendentes" in data
    assert "recados_nao_lidos" in data
    assert isinstance(data["avisos_pendentes"], int)
    assert isinstance(data["recados_nao_lidos"], int)
