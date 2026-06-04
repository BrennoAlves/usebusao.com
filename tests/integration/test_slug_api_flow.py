"""Fluxos de slug nas APIs e URLs públicas."""

from __future__ import annotations

import pytest

from app.models.rota import gerar_slug_rota
from tests.factories import make_empresa, make_rota


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_create_rota_gera_slug(app_client, admin_cookie, integration_db_session):
    empresa = await make_empresa(
        integration_db_session, nome="Empresa API Slug", slug="empresa-api-slug"
    )

    resp = await app_client.post(
        "/api/rotas",
        cookies=admin_cookie,
        json={
            "empresa_id": empresa.id,
            "numero": "901",
            "nome": "Linha API Criação",
            "origem": "Centro",
            "destino": "Bairro",
            "ativa": True,
        },
    )

    assert resp.status_code == 201
    data = resp.json()
    assert data["slug"] == gerar_slug_rota("901", "Linha API Criação")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_patch_recalcula_slug_quando_nome_ou_numero_mudam(
    app_client,
    admin_cookie,
    integration_db_session,
):
    empresa = await make_empresa(integration_db_session, nome="Empresa PATCH", slug="empresa-patch")
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="902",
        nome="Linha Antes",
    )

    resp = await app_client.patch(
        f"/api/rotas/{rota.id}",
        cookies=admin_cookie,
        json={"nome": "Linha Depois"},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["slug"] == gerar_slug_rota("902", "Linha Depois")
    assert data["slug"] != rota.slug


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_colisao_slug_entre_empresas_aplica_sufixo_empresa(
    app_client,
    admin_cookie,
    integration_db_session,
):
    empresa_a = await make_empresa(integration_db_session, nome="Empresa A", slug="empresa-a")
    empresa_b = await make_empresa(integration_db_session, nome="Empresa B", slug="empresa-b")

    payload = {
        "numero": "903",
        "nome": "Linha Colisão",
        "origem": "Centro",
        "destino": "Bairro",
        "ativa": True,
    }

    resp_a = await app_client.post(
        "/api/rotas",
        cookies=admin_cookie,
        json={"empresa_id": empresa_a.id, **payload},
    )
    resp_b = await app_client.post(
        "/api/rotas",
        cookies=admin_cookie,
        json={"empresa_id": empresa_b.id, **payload},
    )

    assert resp_a.status_code == 201
    assert resp_b.status_code == 201

    base_slug = gerar_slug_rota("903", "Linha Colisão")
    assert resp_a.json()["slug"] == base_slug
    assert resp_b.json()["slug"] == f"{base_slug}-empresa-b"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_api_colisao_extrema_aplica_fallback_numerico(
    app_client,
    admin_cookie,
    integration_db_session,
):
    empresa = await make_empresa(
        integration_db_session,
        nome="Empresa Fallback",
        slug="empresa-fallback",
    )
    payload = {
        "empresa_id": empresa.id,
        "numero": "904",
        "nome": "Linha Fallback",
        "origem": "Centro",
        "destino": "Bairro",
        "ativa": True,
    }

    resp_1 = await app_client.post("/api/rotas", cookies=admin_cookie, json=payload)
    resp_2 = await app_client.post("/api/rotas", cookies=admin_cookie, json=payload)
    resp_3 = await app_client.post("/api/rotas", cookies=admin_cookie, json=payload)

    assert resp_1.status_code == 201
    assert resp_2.status_code == 201
    assert resp_3.status_code == 201

    base_slug = gerar_slug_rota("904", "Linha Fallback")
    assert resp_1.json()["slug"] == base_slug
    assert resp_2.json()["slug"] == f"{base_slug}-empresa-fallback"
    assert resp_3.json()["slug"] == f"{base_slug}-empresa-fallback-2"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rota_numerica_ainda_redireciona_para_slug(app_client, integration_db_session):
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Redirect", slug="empresa-redirect"
    )
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="905",
        nome="Linha Redirect",
    )

    response = await app_client.get(f"/rota/{rota.id}", follow_redirects=False)
    assert response.status_code == 301
    assert response.headers["location"] == f"/rota/{rota.slug}"
