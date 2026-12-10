"""CORS: the deployed frontend and local dev may call the API from a browser; other origins may not."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PREFLIGHT = {
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
}


@pytest.fixture(scope="module")
def client() -> TestClient:
    # No lifespan and no route is reached: preflight requests are answered by the CORS middleware alone.
    return TestClient(create_app())


@pytest.mark.parametrize("origin", ["https://medflux-eight.vercel.app", "http://localhost:5173", "http://127.0.0.1:5173"])
def test_preflight_is_allowed_for_the_frontend_origins(client, origin):
    response = client.options("/api/v1/auth/login", headers={"Origin": origin, **PREFLIGHT})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed and "idempotency-key" in allowed


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.vercel.app",  # another tenant on the same host: no wildcard for *.vercel.app
        "https://medflux-eight.vercel.app.evil.example",
        "http://medflux-eight.vercel.app",  # wrong scheme
    ],
)
def test_preflight_is_refused_for_other_origins(client, origin):
    response = client.options("/api/v1/auth/login", headers={"Origin": origin, **PREFLIGHT})
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_credentials_are_not_enabled_because_the_api_uses_bearer_tokens(client):
    response = client.options(
        "/api/v1/auth/login", headers={"Origin": "https://medflux-eight.vercel.app", **PREFLIGHT}
    )
    assert "access-control-allow-credentials" not in response.headers
