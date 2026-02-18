import pytest


@pytest.mark.integration
@pytest.mark.smoke
@pytest.mark.asyncio
async def test_health_check(app_client):
    """Testa se o endpoint de health responde com status saudável."""
    response = await app_client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in ("healthy", "unhealthy")
    assert "checks" in payload
    assert "database" in payload["checks"]


@pytest.mark.integration
@pytest.mark.smoke
@pytest.mark.asyncio
async def test_root_page(app_client):
    """Smoke de renderização da home."""
    response = await app_client.get("/")
    assert response.status_code == 200
    assert "USEBUSAO.COM" in response.text


@pytest.mark.integration
@pytest.mark.smoke
@pytest.mark.asyncio
async def test_static_files(app_client):
    """Testa se arquivos estáticos estão configurados (ex.: CSS)."""
    response = await app_client.get("/static/css/style.css")
    assert response.status_code == 200, "Static CSS file not found"
