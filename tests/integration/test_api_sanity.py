
import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app

@pytest.mark.asyncio
async def test_health_check():
    """Testa se a API está respondendo."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/health")
    # Se não tiver rota /health, tenta / ou api/docs
    if response.status_code == 404:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/")
            
    assert response.status_code in [200, 307], f"Root endpoint failed: {response.status_code}"

@pytest.mark.asyncio
async def test_static_files():
    """Testa se arquivos estáticos estão configurados (ex: css)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/static/css/style.css")
    assert response.status_code == 200, "Static CSS file not found"

