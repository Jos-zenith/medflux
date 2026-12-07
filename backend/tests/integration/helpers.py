"""Helpers shared by integration tests."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.seed.catalogue import DEMO_PASSWORD


class Api:
    """Thin authenticated wrapper around the test client."""

    def __init__(self, client: TestClient, token: str, user: dict):
        self.client = client
        self.token = token
        self.user = user

    def _headers(self, idempotency_key: str | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.token}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def get(self, path: str, **params):
        return self.client.get(f"/api/v1{path}", params=params, headers=self._headers())

    def post(self, path: str, json: dict | None = None, *, key: str | None = None):
        return self.client.post(f"/api/v1{path}", json=json or {}, headers=self._headers(key))

    def patch(self, path: str, json: dict, *, key: str | None = None):
        return self.client.patch(f"/api/v1{path}", json=json, headers=self._headers(key))

    def put(self, path: str, json: dict):
        return self.client.put(f"/api/v1{path}", json=json, headers=self._headers())

    def delete(self, path: str):
        return self.client.delete(f"/api/v1{path}", headers=self._headers())


def login(client: TestClient, email: str, password: str = DEMO_PASSWORD) -> Api:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    body = response.json()
    return Api(client, body["access_token"], body["user"])


def new_key() -> str:
    return uuid.uuid4().hex


ADMIN = "admin@medflux.demo"
HARBOURVIEW_IM = "inventory.harbourview@medflux.demo"
NORTHFIELD_IM = "inventory.northfield@medflux.demo"
PHARMACY = "pharmacy@medflux.demo"
COORDINATOR = "coordinator@medflux.demo"
PROCUREMENT = "procurement@medflux.demo"
