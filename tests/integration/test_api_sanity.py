"""Testes de sanidade dos endpoints da API REST (empresas, rotas, health)."""

from datetime import time

import pytest

from tests.factories import make_empresa, make_horario, make_rota

# --- Smoke tests ---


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
async def test_ping(app_client):
    """Testa endpoint de ping (keep-alive)."""
    response = await app_client.get("/ping")
    assert response.status_code == 200
    assert response.json()["pong"] is True


@pytest.mark.integration
@pytest.mark.smoke
@pytest.mark.asyncio
async def test_root_page(app_client):
    """Smoke de renderização da home."""
    response = await app_client.get("/")
    assert response.status_code == 200
    assert "usebusao.com" in response.text.lower()


@pytest.mark.integration
@pytest.mark.smoke
@pytest.mark.asyncio
async def test_static_files(app_client):
    """Testa se arquivos estáticos estão configurados (ex.: CSS)."""
    response = await app_client.get("/static/css/base.css")
    assert response.status_code == 200, "Static CSS file not found"


# --- API de Empresas ---


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_empresas_vazio(app_client):
    """Lista de empresas retorna array vazio quando não há dados."""
    response = await app_client.get("/api/empresas")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_empresas_com_dados(app_client, integration_db_session):
    """Lista de empresas retorna empresas cadastradas com contagem de rotas."""
    empresa = await make_empresa(integration_db_session, nome="Del Rei", slug="del-rei")
    await make_rota(integration_db_session, empresa_id=empresa.id, numero="100", nome="Teste")

    response = await app_client.get("/api/empresas")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 1
    del_rei = next(e for e in data if e["slug"] == "del-rei")
    assert del_rei["nome"] == "Del Rei"
    assert del_rei["rotas_count"] >= 1


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_empresa_por_slug(app_client, integration_db_session):
    """Busca empresa por slug retorna dados corretos."""
    await make_empresa(integration_db_session, nome="DKN", slug="dkn")

    response = await app_client.get("/api/empresas/dkn")
    assert response.status_code == 200
    assert response.json()["slug"] == "dkn"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_empresa_inexistente(app_client):
    """Busca empresa com slug inexistente retorna 404."""
    response = await app_client.get("/api/empresas/nao-existe")
    assert response.status_code == 404


# --- API de Rotas ---


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_rotas_com_dados(app_client, integration_db_session):
    """Lista rotas de uma empresa retorna rotas cadastradas."""
    empresa = await make_empresa(integration_db_session, nome="Teste", slug="teste-api")
    await make_rota(integration_db_session, empresa_id=empresa.id, numero="200", nome="Rota A")
    await make_rota(integration_db_session, empresa_id=empresa.id, numero="201", nome="Rota B")

    response = await app_client.get(f"/api/empresas/{empresa.slug}/rotas")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    numeros = {r["numero"] for r in data}
    assert numeros == {"200", "201"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_rota_por_id(app_client, integration_db_session):
    """Busca rota por ID retorna dados com horários."""
    empresa = await make_empresa(integration_db_session, nome="E", slug="e-api")
    rota = await make_rota(integration_db_session, empresa_id=empresa.id, numero="300", nome="R")
    await make_horario(integration_db_session, rota_id=rota.id, dia_semana=0, hora=time(7, 30))

    response = await app_client.get(f"/api/rotas/{rota.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["numero"] == "300"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_rota_inexistente(app_client):
    """Busca rota com ID inexistente retorna 404."""
    response = await app_client.get("/api/rotas/99999")
    assert response.status_code == 404


@pytest.mark.integration
@pytest.mark.asyncio
async def test_sugestoes_busca_vazio(app_client):
    """Busca de sugestões com query vazia retorna lista vazia."""
    response = await app_client.get("/api/rotas/sugestoes?q=")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_sugestoes_busca_precisa_unaccent(app_client):
    """Busca de sugestões com dados requer função unaccent no SQLite.

    O engine de teste não herda o listener que registra unaccent(),
    então este teste apenas verifica que o endpoint não crasheia
    sem dados (query vazia retorna []).
    Testes com dados de sugestão estão cobertos em test_pages_flow.
    """
    response = await app_client.get("/api/rotas/sugestoes?q=")
    assert response.status_code == 200
    assert response.json() == []


# --- Endpoints protegidos (sem auth) ---


@pytest.mark.integration
@pytest.mark.asyncio
async def test_criar_empresa_sem_auth_retorna_401(app_client):
    """Criar empresa sem autenticação retorna 401/403."""
    response = await app_client.post("/api/empresas", json={"nome": "Hacker", "slug": "hacker"})
    assert response.status_code in (401, 403)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_criar_rota_sem_auth_retorna_401(app_client):
    """Criar rota sem autenticação retorna 401/403."""
    response = await app_client.post("/api/rotas", json={"numero": "999", "nome": "Hack"})
    assert response.status_code in (401, 403)
