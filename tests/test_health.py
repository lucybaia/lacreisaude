"""Testes do endpoint /health e das configurações de segurança."""

import json
from unittest import mock

import pytest
from django.db import DatabaseError
from django.test import Client

# Simula a requisição chegando pelo ALB com TLS, como em produção.
HTTPS = {"secure": True}


@pytest.fixture
def client():
    return Client()


@pytest.mark.django_db
def test_health_returns_200_and_json(client):
    response = client.get("/health", **HTTPS)

    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    body = json.loads(response.content)
    assert body["status"] == "ok"
    assert body["checks"]["database"] == "ok"
    assert "version" in body


@pytest.mark.django_db
def test_health_with_trailing_slash(client):
    assert client.get("/health/", **HTTPS).status_code == 200


@pytest.mark.django_db
def test_health_rejects_non_get(client):
    assert client.post("/health", **HTTPS).status_code == 405


@pytest.mark.django_db
def test_health_returns_503_when_database_is_down(client):
    with mock.patch("health.views.connection.cursor", side_effect=DatabaseError("boom")):
        response = client.get("/health", **HTTPS)

    assert response.status_code == 503
    body = json.loads(response.content)
    assert body["status"] == "degraded"
    # Não vaza a mensagem interna do erro para o cliente.
    assert "boom" not in response.content.decode()


@pytest.mark.django_db
def test_health_is_exempt_from_https_redirect(client, settings):
    """O health check do ALB usa HTTP puro: não pode receber 301."""
    settings.SECURE_SSL_REDIRECT = True
    assert client.get("/health").status_code == 200


def test_other_routes_redirect_to_https(client, settings):
    settings.SECURE_SSL_REDIRECT = True
    response = client.get("/qualquer-rota")
    assert response.status_code == 301
    assert response["Location"].startswith("https://")


@pytest.mark.django_db
def test_security_headers_present(client):
    response = client.get("/health", **HTTPS)
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["X-Frame-Options"] == "DENY"


@pytest.mark.django_db
def test_cors_allows_only_configured_origin(client, settings):
    settings.CORS_ALLOWED_ORIGINS = ["https://app.lacreisaude.com.br"]

    allowed = client.get("/health", HTTP_ORIGIN="https://app.lacreisaude.com.br", **HTTPS)
    denied = client.get("/health", HTTP_ORIGIN="https://site-malicioso.example", **HTTPS)

    assert allowed["Access-Control-Allow-Origin"] == "https://app.lacreisaude.com.br"
    assert "Access-Control-Allow-Origin" not in denied


def test_debug_is_disabled_by_default(settings):
    assert settings.DEBUG is False


def test_wsgi_application_loads():
    from core.wsgi import application

    assert callable(application)
