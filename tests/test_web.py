"""One-process deployment: the API under /api, the built React app everywhere else."""

import pytest
from fastapi.testclient import TestClient

from app.web import create_app

from tests.conftest import auth


@pytest.fixture
def dist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets" / "app.js").write_text("console.log('app')")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    (tmp_path.parent / "secret.txt").write_text("do not serve")
    return tmp_path


def test_api_is_under_api_and_pages_get_the_app(dist, hr_user):
    with TestClient(create_app(dist)) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/documents", headers=auth(hr_user)).status_code == 200
        assert client.get("/api/documents").status_code == 401
        for page in ("/", "/documents", "/login", "/users/anything"):
            response = client.get(page)
            assert response.status_code == 200 and "id=root" in response.text, page
            assert "default-src 'self'" in response.headers["content-security-policy"]
            assert response.headers["x-frame-options"] == "DENY"
        assert client.get("/assets/app.js").text == "console.log('app')"
        assert client.get("/favicon.svg").text == "<svg/>"


def test_files_outside_the_build_are_never_served(dist):
    with TestClient(create_app(dist)) as client:
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
            assert "do not serve" not in client.get(path).text, path


def test_api_keeps_its_own_headers(dist):
    with TestClient(create_app(dist)) as client:
        response = client.get("/api/health")
        assert response.headers["cache-control"] == "no-store"
        assert "content-security-policy" not in response.headers


def test_missing_build_explains_what_to_do(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/api/health").status_code == 200
        response = client.get("/")
        assert response.status_code == 503 and "npm run build" in response.json()["detail"]
