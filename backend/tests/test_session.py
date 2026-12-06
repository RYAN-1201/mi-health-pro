from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mihp.api import routes_auth
from mihp.api.app import create_app
from mihp.config import Settings


@pytest.fixture(autouse=True)
def clear_login_limiter():
    routes_auth._login_failures.clear()
    yield
    routes_auth._login_failures.clear()


def _strict(settings: Settings) -> Settings:
    return Settings.from_env(
        data_dir=settings.data_dir,
        db_path=settings.db_path,
        master_key=settings.master_key,
        require_auth=True,
        admin_password="s3cret",
    )


def test_password_is_auto_generated_on_first_boot(settings: Settings):
    assert settings.admin_password is None
    strict = Settings.from_env(
        data_dir=settings.data_dir,
        db_path=settings.db_path,
        master_key=settings.master_key,
        require_auth=True,
        admin_password=None,
    )
    with TestClient(create_app(strict)) as client:
        password_file = strict.admin_password_file
        assert password_file.exists()
        password = password_file.read_text(encoding="utf-8").strip()
        assert len(password) >= 16

        assert client.get("/api/auth/session").json()["data"]["authenticated"] is False
        login = client.post("/api/auth/session", json={"password": password})
        assert login.status_code == 200
        assert client.get("/api/status").status_code == 200


def test_session_cookie_lifecycle(settings: Settings):
    with TestClient(create_app(_strict(settings))) as client:
        status = client.get("/api/auth/session").json()["data"]
        assert status == {"authenticated": False, "mode": "password"}

        assert client.get("/api/status").status_code == 401

        bad = client.post("/api/auth/session", json={"password": "nope"})
        assert bad.status_code == 401
        assert bad.json()["detail"] == "密码不正确"

        good = client.post("/api/auth/session", json={"password": "s3cret"})
        assert good.status_code == 200
        assert "mihp_session" in good.cookies
        assert client.get("/api/status").status_code == 200

        assert client.delete("/api/auth/session").status_code == 200
        assert client.get("/api/status").status_code == 401


def test_tampered_cookie_is_rejected(settings: Settings):
    with TestClient(create_app(_strict(settings))) as client:
        client.post("/api/auth/session", json={"password": "s3cret"})
        token = client.cookies.get("mihp_session")
        assert token
        tampered = token[:-2] + ("aa" if token[-2:] != "aa" else "bb")
        client.cookies.set("mihp_session", tampered)
        assert client.get("/api/status").status_code == 401


def test_login_is_rate_limited(settings: Settings):
    with TestClient(create_app(_strict(settings))) as client:
        for _ in range(5):
            assert client.post("/api/auth/session", json={"password": "wrong"}).status_code == 401
        blocked = client.post("/api/auth/session", json={"password": "s3cret"})
        assert blocked.status_code == 429


def test_open_mode_needs_no_password(settings: Settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/auth/session").json()["data"]["mode"] == "open"
        assert client.get("/api/status").status_code == 200


def test_changing_the_password_invalidates_old_sessions(settings: Settings):
    with TestClient(create_app(_strict(settings))) as client:
        client.post("/api/auth/session", json={"password": "s3cret"})
        assert client.get("/api/status").status_code == 200
        # Operator rotates the password; the cookie embeds its fingerprint.
        client.app.state.admin_password = "rotated-password"
        assert client.get("/api/status").status_code == 401
