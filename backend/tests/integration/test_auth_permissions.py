"""Authentication, role-based permissions, facility scoping and the error envelope."""

from tests.integration.helpers import ADMIN, HARBOURVIEW_IM, PROCUREMENT, login


def test_health_is_public(client, seeded):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_login_returns_tokens_and_permissions(client, seeded):
    api = login(client, ADMIN)
    assert api.user["role_code"] == "ADMIN"
    assert "transfer:approve" in api.user["permissions"]
    me = api.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == ADMIN


def test_bad_credentials_use_error_envelope(client, seeded):
    response = client.post("/api/v1/auth/login", json={"email": ADMIN, "password": "wrong-password"})
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "UNAUTHORIZED"
    assert "password" in body["error"]["message"].lower()


def test_unknown_email_and_wrong_password_look_identical(client, seeded):
    a = client.post("/api/v1/auth/login", json={"email": "nobody@medflux.demo", "password": "x"})
    b = client.post("/api/v1/auth/login", json={"email": ADMIN, "password": "x"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_missing_and_invalid_tokens_are_rejected(client, seeded):
    assert client.get("/api/v1/analytics/dashboard").status_code == 401
    response = client.get("/api/v1/analytics/dashboard", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid access token."


def test_refresh_token_cannot_be_used_as_access_token(client, seeded):
    tokens = client.post("/api/v1/auth/login", json={"email": ADMIN, "password": "MedFlux-Demo-2026"}).json()
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert response.status_code == 401
    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    assert rotated.json()["access_token"] != tokens["access_token"]


def test_validation_errors_use_envelope(client, seeded):
    response = client.post("/api/v1/auth/login", json={"email": "not-an-email", "password": ""})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["details"]


def test_role_without_permission_gets_403(client, seeded):
    procurement = login(client, PROCUREMENT)
    response = procurement.post("/transfers/1/approve")
    assert response.status_code == 403
    assert response.json()["error"]["details"]["missing"] == ["transfer:approve"]
    assert procurement.post("/simulation/reset").status_code == 403
    assert procurement.get("/users").status_code == 403


def test_facility_staff_cannot_record_consumption_elsewhere(client, seeded, ids):
    harbourview = login(client, HARBOURVIEW_IM)
    response = harbourview.post(
        "/consumption",
        {"facility_id": ids["facility"]["FAC-02"], "medicine_id": ids["medicine"]["MED-003"], "quantity": 1},
    )
    assert response.status_code == 403


def test_admin_can_manage_users_and_deactivated_users_cannot_log_in(client, seeded):
    admin = login(client, ADMIN)
    created = admin.post(
        "/users",
        {"name": "Test Pharmacist", "email": "test.pharmacist@medflux.demo", "password": "a-long-password-1", "role_code": "PHARMACY_ADMIN"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    assert login(client, "test.pharmacist@medflux.demo", "a-long-password-1").user["role_code"] == "PHARMACY_ADMIN"
    assert admin.patch(f"/users/{user_id}", {"is_active": False}).status_code == 200
    response = client.post("/api/v1/auth/login", json={"email": "test.pharmacist@medflux.demo", "password": "a-long-password-1"})
    assert response.status_code == 401
    duplicate = admin.post(
        "/users",
        {"name": "Again", "email": "test.pharmacist@medflux.demo", "password": "a-long-password-1", "role_code": "ADMIN"},
    )
    assert duplicate.status_code == 409


def test_login_events_are_audited(client, seeded):
    admin = login(client, ADMIN)
    logs = admin.get("/audit-logs", action="LOGIN").json()
    assert logs["total"] >= 1
    assert logs["items"][0]["action"] == "LOGIN"
