"""The public demo: startup setup, the shared demo login, the question limit and framing."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import demo_setup
from app.config import get_settings
from app.database.models import Department, Document, User
from app.dependencies import get_llm
from app.llm.client import LLMError
from app.main import app
from app.security.passwords import verify_password
from app.web import create_app

from tests.conftest import PASSWORD, auth, make_user

client = TestClient(app)
DEMO = "demo@acme.example"


@pytest.fixture
def demo_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "demo_email", DEMO)
    monkeypatch.setattr(settings, "demo_password", "Demo-Pass-2026")
    return settings


@pytest.fixture
def setup_env(session_factory, demo_settings, monkeypatch):
    seeded = []

    def fake_seed():
        seeded.append(1)
        with session_factory() as db:
            hr = Department(name="HR")
            db.add(hr)
            db.flush()
            db.add(Document(id="doc_1", filename="a.txt", extension=".txt", department_id=hr.id))
            db.commit()

    monkeypatch.setattr(demo_setup, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(demo_setup.seed_samples, "main", fake_seed)
    monkeypatch.setenv("ADMIN_PASSWORD", "Admin-Pass-2026")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    return seeded


def test_startup_loads_documents_once_and_creates_both_accounts(setup_env, db):
    demo_setup.main()
    demo_setup.main()  # a second start: no second load, same accounts
    assert len(setup_env) == 1
    users = {u.email: u for u in db.scalars(select(User))}
    assert set(users) == {"admin@example.com", DEMO}
    assert users["admin@example.com"].role == "admin"
    demo = users[DEMO]
    assert demo.role == "employee" and demo.department.name == "HR" and demo.is_active
    assert verify_password("Demo-Pass-2026", demo.password_hash)


def test_startup_skips_accounts_without_a_good_password(setup_env, db, monkeypatch, capsys):
    monkeypatch.setenv("ADMIN_PASSWORD", "weak")
    monkeypatch.setattr(get_settings(), "demo_password", "")
    demo_setup.main()
    assert db.scalars(select(User)).all() == []
    out = capsys.readouterr().out
    assert "Administrator: password not accepted" in out and "Demo account: no password set" in out


def test_demo_login_is_shown_only_when_switched_on(demo_settings, monkeypatch):
    assert client.get("/auth/demo-login").json() == {}
    monkeypatch.setattr(demo_settings, "demo_show_login", True)
    assert client.get("/auth/demo-login").json() == {"email": DEMO, "password": "Demo-Pass-2026"}


def test_shared_demo_password_cannot_be_changed(demo_settings, db, hr_user):
    demo = make_user(db, DEMO)
    body = {"current_password": PASSWORD, "new_password": "Locked-Out-2026"}
    assert client.post("/auth/change-password", json=body, headers=auth(demo)).status_code == 403
    assert client.post("/auth/change-password", json=body, headers=auth(hr_user)).status_code == 204


def test_questions_per_hour_limit(hr_user, finance_user, monkeypatch):
    def failing_llm(*args, **kwargs):
        raise LLMError("no model in tests")

    monkeypatch.setattr("app.api.chat.answer_question", failing_llm)
    monkeypatch.setitem(app.dependency_overrides, get_llm, lambda: None)
    monkeypatch.setattr(get_settings(), "questions_per_hour", 2)
    ask = lambda user: client.post("/chat/ask", json={"question": "Leave days?"}, headers=auth(user))  # noqa: E731
    assert [ask(hr_user).status_code for _ in range(3)] == [502, 502, 429]
    assert "2 questions per hour" in ask(hr_user).json()["detail"]
    assert ask(finance_user).status_code == 502  # the limit is per user


def test_named_sites_may_frame_the_pages(tmp_path):
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "assets").mkdir()
    with TestClient(create_app(tmp_path, frame_ancestors="https://huggingface.co")) as web:
        headers = web.get("/").headers
    assert "frame-ancestors https://huggingface.co" in headers["content-security-policy"]
    assert "x-frame-options" not in headers
    with TestClient(create_app(tmp_path, frame_ancestors="")) as web:
        headers = web.get("/").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
