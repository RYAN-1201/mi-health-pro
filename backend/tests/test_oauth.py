from __future__ import annotations

import base64
import hashlib

import pytest
from fastapi.testclient import TestClient

from mihp.api.app import create_app
from mihp.config import Settings

REDIRECT = "http://localhost:9999/callback"


def _app(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def _pkce() -> tuple[str, str]:
    verifier = "a" * 64 + "verifier"
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


@pytest.fixture
def strict(settings: Settings) -> Settings:
    return Settings.from_env(
        data_dir=settings.data_dir,
        db_path=settings.db_path,
        master_key=settings.master_key,
        require_auth=True,
        admin_password="s3cret",
        public_url="http://testserver",
    )


def test_discovery_metadata(client_strict: TestClient):
    resource = client_strict.get("/.well-known/oauth-protected-resource").json()
    assert resource["resource"] == "http://testserver/mcp"
    assert resource["authorization_servers"] == ["http://testserver"]

    server = client_strict.get("/.well-known/oauth-authorization-server").json()
    assert server["authorization_endpoint"].endswith("/oauth/authorize")
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert "registration_endpoint" in server


def test_dynamic_registration(client_strict: TestClient):
    response = client_strict.post(
        "/oauth/register",
        json={"client_name": "Claude", "redirect_uris": [REDIRECT]},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["client_id"].startswith("mihp_")
    assert body["redirect_uris"] == [REDIRECT]
    assert "client_secret" not in body


def test_registration_rejects_bad_redirect(client_strict: TestClient):
    response = client_strict.post(
        "/oauth/register", json={"redirect_uris": ["ftp://nope"]}
    )
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_redirect_uri"


def test_full_authorization_code_flow(client_strict: TestClient):
    client_id = client_strict.post(
        "/oauth/register", json={"client_name": "t", "redirect_uris": [REDIRECT]}
    ).json()["client_id"]
    verifier, challenge = _pkce()

    page = client_strict.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "scope": "read sync",
            "state": "xyz",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert page.status_code == 200
    assert "Mi Health Pro" in page.text

    wrong = client_strict.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "scope": "read",
            "state": "xyz",
            "code_challenge": challenge,
            "password": "nope",
        },
        follow_redirects=False,
    )
    assert wrong.status_code == 200
    assert "密码不正确" in wrong.text

    approved = client_strict.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "scope": "read sync",
            "state": "xyz",
            "code_challenge": challenge,
            "password": "s3cret",
        },
        follow_redirects=False,
    )
    assert approved.status_code == 302
    location = approved.headers["location"]
    assert location.startswith(REDIRECT + "?code=")
    assert "state=xyz" in location
    code = location.split("code=")[1].split("&")[0]

    bad = client_strict.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_verifier": "wrong-verifier",
        },
    )
    assert bad.status_code == 400
    assert bad.json()["error"] == "invalid_grant"

    token_response = client_strict.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
        },
    )
    assert token_response.status_code == 200
    tokens = token_response.json()
    assert tokens["token_type"] == "Bearer"
    assert tokens["scope"] == "read sync"

    # The access token works on REST and MCP.
    status = client_strict.get(
        "/api/status", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert status.status_code == 200

    refreshed = client_strict.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != tokens["access_token"]

    # Rotated refresh token: the old one is revoked.
    reused = client_strict.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert reused.status_code == 400


def test_mcp_challenge_points_at_metadata(client_strict: TestClient):
    response = client_strict.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={"Accept": "application/json, text/event-stream"},
    )
    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert "resource_metadata=" in challenge
    assert challenge.endswith('scope="read sync"')


@pytest.fixture
def client_strict(strict: Settings):
    with TestClient(create_app(strict)) as test_client:
        yield test_client


def test_metadata_follows_the_request_host(settings: Settings):
    """A hardcoded public URL breaks clients that reach the server by another name."""
    loose = Settings.from_env(
        data_dir=settings.data_dir,
        db_path=settings.db_path,
        master_key=settings.master_key,
        require_auth=False,
        public_url=None,
    )
    with TestClient(create_app(loose)) as client:
        data = client.get("/.well-known/oauth-protected-resource").json()
        assert data["resource"] == "http://testserver/mcp"
        assert data["authorization_servers"] == ["http://testserver"]


def test_public_url_overrides_the_request_host(settings: Settings):
    strict = Settings.from_env(
        data_dir=settings.data_dir,
        db_path=settings.db_path,
        master_key=settings.master_key,
        require_auth=False,
        public_url="https://health.example.com",
    )
    with TestClient(create_app(strict)) as client:
        data = client.get("/.well-known/oauth-protected-resource").json()
        assert data["resource"] == "https://health.example.com/mcp"
