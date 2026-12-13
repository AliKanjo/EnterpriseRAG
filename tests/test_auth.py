from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database.models import AuditLog
from app.main import app
from app.security.passwords import password_problem
from app.security.tokens import ALGORITHM, _secret, create_access_token

from tests.conftest import PASSWORD, auth, make_user

client = TestClient(app)


def _login(email, password=PASSWORD):
    return client.post("/auth/login", data={"username": email, "password": password})


def test_login_returns_working_token(hr_user):
    response = _login("HANA@acme.example")  # e-mail is case-insensitive
    assert response.status_code == 200
    token = response.json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == "hana@acme.example"
    assert "password_hash" not in me.json()


def test_wrong_password_and_unknown_email_look_the_same(hr_user):
    wrong, unknown = _login("hana@acme.example", "Wrong-Pass-123"), _login("nobody@acme.example")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_inactive_user_cannot_log_in_or_use_old_token(db, departments):
    user = make_user(db, "gone@acme.example", department=departments["HR"], active=False)
    assert _login("gone@acme.example").status_code == 401
    assert client.get("/auth/me", headers=auth(user)).status_code == 401


def test_repeated_failures_are_locked_out(hr_user):
    for _ in range(5):
        assert _login("hana@acme.example", "Wrong-Pass-123").status_code == 401
    assert _login("hana@acme.example").status_code == 429  # even the right password, while locked


def test_logins_are_audited(db, hr_user):
    _login("hana@acme.example", "Wrong-Pass-123")
    _login("hana@acme.example")
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert actions == ["login_failed", "login"]


def test_missing_tampered_and_expired_tokens_are_rejected(hr_user):
    assert client.get("/auth/me").status_code == 401
    token = create_access_token(hr_user.id)
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {tampered}"}).status_code == 401
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    expired = jwt.encode({"sub": str(hr_user.id), "iat": past, "exp": past + timedelta(minutes=1),
                          "type": "access"}, _secret(), algorithm=ALGORITHM)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    forged = jwt.encode({"sub": str(hr_user.id), "exp": datetime.now(timezone.utc) + timedelta(hours=1),
                         "type": "access"}, "a-different-secret-that-is-long-enough!!", algorithm=ALGORITHM)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_change_password(hr_user):
    headers = auth(hr_user)
    bad = client.post("/auth/change-password", headers=headers,
                      json={"current_password": "nope", "new_password": "Another-Pass-77"})
    assert bad.status_code == 400
    weak = client.post("/auth/change-password", headers=headers,
                       json={"current_password": PASSWORD, "new_password": "short"})
    assert weak.status_code == 422
    ok = client.post("/auth/change-password", headers=headers,
                     json={"current_password": PASSWORD, "new_password": "Another-Pass-77"})
    assert ok.status_code == 204
    assert _login("hana@acme.example", "Another-Pass-77").status_code == 200


def test_password_rules():
    assert password_problem("short1A")
    assert password_problem("alllowercase123")
    assert password_problem("No-Digits-Here-At-All")
    assert password_problem("Good-Password-2026") is None


# ---------- user administration ----------

def test_only_admins_manage_users(admin, hr_user, departments):
    body = {"email": "new@acme.example", "full_name": "New", "password": "Brand-New-Pass-1",
            "department_id": departments["IT"].id}
    assert client.post("/users", json=body, headers=auth(hr_user)).status_code == 403
    assert client.get("/users", headers=auth(hr_user)).status_code == 403
    created = client.post("/users", json=body, headers=auth(admin))
    assert created.status_code == 201 and created.json()["role"] == "employee"
    assert client.post("/users", json=body, headers=auth(admin)).status_code == 409
    assert _login("new@acme.example", "Brand-New-Pass-1").status_code == 200


def test_user_create_validation(admin):
    weak = {"email": "a@acme.example", "full_name": "A", "password": "weak"}
    assert client.post("/users", json=weak, headers=auth(admin)).status_code == 422
    bad_dept = {"email": "b@acme.example", "full_name": "B", "password": "Brand-New-Pass-1", "department_id": 999}
    assert client.post("/users", json=bad_dept, headers=auth(admin)).status_code == 422
    bad_email = {"email": "not-an-email", "full_name": "C", "password": "Brand-New-Pass-1"}
    assert client.post("/users", json=bad_email, headers=auth(admin)).status_code == 422


def test_admin_updates_user_and_it_is_audited(db, admin, hr_user):
    response = client.patch(f"/users/{hr_user.id}", json={"is_active": False}, headers=auth(admin))
    assert response.status_code == 200 and response.json()["is_active"] is False
    assert client.get("/auth/me", headers=auth(hr_user)).status_code == 401
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "user_updated"))
    assert entry.actor_id == admin.id and entry.details == {"is_active": False}


def test_password_reset_is_not_written_to_audit_log(db, admin, hr_user):
    client.patch(f"/users/{hr_user.id}", json={"password": "Reset-Password-9"}, headers=auth(admin))
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "user_updated"))
    assert entry.details == {"password": "reset"}


def test_admin_cannot_lock_themselves_out(admin):
    assert client.patch(f"/users/{admin.id}", json={"role": "employee"}, headers=auth(admin)).status_code == 400
    assert client.patch(f"/users/{admin.id}", json={"is_active": False}, headers=auth(admin)).status_code == 400


def test_departments(admin, hr_user):
    assert client.post("/departments", json={"name": "Legal"}, headers=auth(hr_user)).status_code == 403
    assert client.post("/departments", json={"name": "Legal"}, headers=auth(admin)).status_code == 201
    assert client.post("/departments", json={"name": "legal"}, headers=auth(admin)).status_code == 409
    names = [d["name"] for d in client.get("/departments", headers=auth(hr_user)).json()]
    assert "Legal" in names  # every logged-in user can read department names
    assert client.get("/departments").status_code == 401


def test_security_headers():
    response = client.get("/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
