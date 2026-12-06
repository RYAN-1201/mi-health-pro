"""OAuth 2.1 authorization server for MCP.

Some MCP clients cannot send a custom header — they only implement the
authorization flow from the MCP spec. This module makes Mi Health Pro act as
both the authorization server and the resource server:

    client ──register──▶ /oauth/register          (RFC 7591, public client + PKCE)
    client ──browser───▶ /oauth/authorize         (password gate, consent)
    client ──token─────▶ /oauth/token             (code + PKCE → access/refresh)
    client ──Bearer────▶ /mcp                     (opaque token, hashed at rest)

Nothing here stores a plaintext token. Access tokens are short-lived and refresh
tokens rotate on every use.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

from .config import Settings
from .db import Database
from .timeutil import iso_utc, parse_dt, utcnow

ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
CODE_TTL = timedelta(minutes=5)
ALLOWED_SCOPES = ("read", "sync")


class OAuthError(ValueError):
    def __init__(self, error: str, description: str, status: int = 400):
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _now() -> str:
    return iso_utc(utcnow())


def _expired(iso: str) -> bool:
    moment = parse_dt(iso)
    return moment is None or moment <= utcnow()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def normalize_scope(raw: str | None) -> str:
    requested = [item for item in (raw or "").split() if item]
    if not requested:
        return "read"
    invalid = [item for item in requested if item not in ALLOWED_SCOPES]
    if invalid:
        raise OAuthError("invalid_scope", f"unsupported scope: {', '.join(invalid)}")
    return " ".join(sorted(set(requested)))


def _valid_redirect(uri: str) -> bool:
    try:
        parsed = urlparse(uri)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.fragment:
        return False
    return bool(parsed.netloc)


def verify_pkce(verifier: str, challenge: str) -> bool:
    if not verifier or not challenge:
        return False
    digest = hashlib.sha256(verifier.encode()).digest()
    return secrets.compare_digest(_b64url(digest), challenge)


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    scope: str


class OAuthService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    # --- discovery ---------------------------------------------------------

    @staticmethod
    def protected_resource_metadata(issuer: str) -> dict:
        return {
            "resource": f"{issuer}/mcp",
            "authorization_servers": [issuer],
            "scopes_supported": list(ALLOWED_SCOPES),
            "bearer_methods_supported": ["header"],
            "resource_name": "Mi Health Pro",
        }

    @staticmethod
    def authorization_server_metadata(issuer: str) -> dict:
        return {
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/oauth/authorize",
            "token_endpoint": f"{issuer}/oauth/token",
            "registration_endpoint": f"{issuer}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
            "scopes_supported": list(ALLOWED_SCOPES),
        }

    # --- dynamic client registration (RFC 7591) ----------------------------

    def register_client(self, payload: dict) -> dict:
        redirect_uris = payload.get("redirect_uris")
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise OAuthError("invalid_client_metadata", "redirect_uris is required")
        clean: list[str] = []
        for uri in redirect_uris:
            if not isinstance(uri, str) or not _valid_redirect(uri):
                raise OAuthError("invalid_redirect_uri", f"invalid redirect_uri: {uri!r}")
            clean.append(uri)

        method = payload.get("token_endpoint_auth_method") or "none"
        if method not in ("none", "client_secret_post"):
            raise OAuthError(
                "invalid_client_metadata", "only none and client_secret_post are supported"
            )

        client_id = "mihp_" + secrets.token_urlsafe(16)
        secret = "mihp_cs_" + secrets.token_urlsafe(32) if method == "client_secret_post" else None
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO oauth_clients (client_id, client_secret_hash, client_name, "
                "redirect_uris, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    client_id,
                    _hash(secret) if secret else None,
                    str(payload.get("client_name") or "MCP client")[:120],
                    json.dumps(clean),
                    _now(),
                ),
            )
        response: dict[str, Any] = {
            "client_id": client_id,
            "client_id_issued_at": int(utcnow().timestamp()),
            "client_name": payload.get("client_name") or "MCP client",
            "redirect_uris": clean,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": method,
            "scope": " ".join(ALLOWED_SCOPES),
        }
        if secret:
            response["client_secret"] = secret
        return response

    def get_client(self, client_id: str) -> dict | None:
        return self.db.query_one("SELECT * FROM oauth_clients WHERE client_id = ?", (client_id,))

    # --- authorization code -------------------------------------------------

    def create_code(
        self, client_id: str, redirect_uri: str, scope: str, challenge: str
    ) -> str:
        client = self.get_client(client_id)
        if client is None:
            raise OAuthError("invalid_client", "unknown client_id", status=400)
        allowed = json.loads(client["redirect_uris"])
        if redirect_uri not in allowed:
            raise OAuthError("invalid_request", "redirect_uri does not match the registration")
        if not challenge:
            raise OAuthError("invalid_request", "code_challenge is required (S256)")

        code = secrets.token_urlsafe(32)
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM oauth_codes WHERE expires_at < ?", (_now(),))
            conn.execute(
                "INSERT INTO oauth_codes (code_hash, client_id, redirect_uri, scope, "
                "code_challenge, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    _hash(code),
                    client_id,
                    redirect_uri,
                    normalize_scope(scope),
                    challenge,
                    iso_utc(utcnow() + CODE_TTL),
                    _now(),
                ),
            )
        return code

    def _consume_code(self, code: str, client_id: str, redirect_uri: str, verifier: str) -> str:
        row = self.db.query_one("SELECT * FROM oauth_codes WHERE code_hash = ?", (_hash(code),))
        if row is None or int(row["used"]) or _expired(row["expires_at"]):
            raise OAuthError("invalid_grant", "authorization code is invalid or expired")
        if row["client_id"] != client_id:
            raise OAuthError("invalid_grant", "code was issued to a different client")
        if row["redirect_uri"] != redirect_uri:
            raise OAuthError("invalid_grant", "redirect_uri does not match")
        if not verify_pkce(verifier, row["code_challenge"]):
            raise OAuthError("invalid_grant", "PKCE verification failed")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE oauth_codes SET used = 1 WHERE code_hash = ?", (row["code_hash"],)
            )
        return str(row["scope"])

    # --- tokens -------------------------------------------------------------

    def _issue(self, client_id: str, scope: str) -> TokenPair:
        access = "mihp_at_" + secrets.token_urlsafe(32)
        refresh = "mihp_rt_" + secrets.token_urlsafe(32)
        now = utcnow()
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM oauth_tokens WHERE expires_at < ?", (_now(),))
            conn.executemany(
                "INSERT INTO oauth_tokens (token_hash, kind, client_id, scope, expires_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        _hash(access),
                        "access",
                        client_id,
                        scope,
                        iso_utc(now + ACCESS_TTL),
                        _now(),
                    ),
                    (
                        _hash(refresh),
                        "refresh",
                        client_id,
                        scope,
                        iso_utc(now + REFRESH_TTL),
                        _now(),
                    ),
                ],
            )
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            expires_in=int(ACCESS_TTL.total_seconds()),
            scope=scope,
        )

    def exchange_code(
        self,
        code: str,
        client_id: str,
        redirect_uri: str,
        verifier: str,
        client_secret: str | None = None,
    ) -> TokenPair:
        self._check_client_secret(client_id, client_secret)
        scope = self._consume_code(code, client_id, redirect_uri, verifier)
        return self._issue(client_id, scope)

    def refresh(
        self, refresh_token: str, client_id: str, client_secret: str | None = None
    ) -> TokenPair:
        self._check_client_secret(client_id, client_secret)
        row = self.db.query_one(
            "SELECT * FROM oauth_tokens WHERE token_hash = ? AND kind = 'refresh'",
            (_hash(refresh_token),),
        )
        if row is None or int(row["revoked"]) or _expired(row["expires_at"]):
            raise OAuthError("invalid_grant", "refresh token is invalid or expired")
        if row["client_id"] != client_id:
            raise OAuthError("invalid_grant", "refresh token belongs to another client")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE oauth_tokens SET revoked = 1 WHERE token_hash = ?", (row["token_hash"],)
            )
        return self._issue(client_id, str(row["scope"]))

    def _check_client_secret(self, client_id: str, secret: str | None) -> None:
        client = self.get_client(client_id)
        if client is None:
            raise OAuthError("invalid_client", "unknown client_id", status=401)
        expected = client["client_secret_hash"]
        if expected and (not secret or not secrets.compare_digest(_hash(secret), expected)):
            raise OAuthError("invalid_client", "invalid client_secret", status=401)

    def verify_access_token(self, token: str) -> dict | None:
        row = self.db.query_one(
            "SELECT * FROM oauth_tokens WHERE token_hash = ? AND kind = 'access'",
            (_hash(token),),
        )
        if row is None or int(row["revoked"]) or _expired(row["expires_at"]):
            return None
        return {
            "client_id": str(row["client_id"]),
            "scopes": frozenset(scope for scope in str(row["scope"]).split() if scope),
        }


def issuer_from(request, settings: Settings) -> str:
    """Public base URL, honouring a reverse proxy."""
    if settings.public_url:
        return settings.public_url
    forwarded = request.headers.get("x-forwarded-proto")
    scheme = forwarded.split(",")[0].strip() if forwarded else request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if not host:
        host = request.url.netloc
    return f"{scheme}://{host}"
