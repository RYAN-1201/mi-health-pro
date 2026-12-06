"""Signed browser sessions for the web UI.

The SPA is served over the public internet, so a password gate is required even
though MCP clients use API keys / OAuth. The cookie is HMAC-signed with a secret
that lives in the database and is generated on first use; nothing secret is
stored in the cookie itself.

Deliberately not a JWT: one server, one audience, no need for the extra surface.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import timedelta

from .db import Database
from .timeutil import utcnow

COOKIE_NAME = "mihp_session"
SESSION_TTL = timedelta(days=14)
_SECRET_SETTING = "session_secret"
_REVISION_SETTING = "session_revision"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _secret(db: Database) -> bytes:
    raw = db.get_setting(_SECRET_SETTING)
    if raw:
        return _unb64(raw)
    generated = secrets.token_bytes(32)
    db.set_setting(_SECRET_SETTING, _b64(generated))
    return generated


def revision(db: Database) -> str:
    """Bumped on logout-all so every outstanding cookie stops verifying."""
    value = db.get_setting(_REVISION_SETTING) or "0"
    return value


def bump_revision(db: Database) -> None:
    db.set_setting(_REVISION_SETTING, str(int(revision(db)) + 1))


def _sign(secret: bytes, blob: str) -> str:
    return _b64(hmac.new(secret, blob.encode(), hashlib.sha256).digest())


def fingerprint(admin_password: str) -> str:
    """Bound into the cookie so changing the password invalidates old sessions."""
    return hashlib.sha256(admin_password.encode()).hexdigest()[:16]


def issue(db: Database, password_fingerprint: str, ttl: timedelta = SESSION_TTL) -> str:
    payload = {
        "sub": "web",
        "rev": revision(db),
        "fp": password_fingerprint,
        "exp": int((utcnow() + ttl).timestamp()),
    }
    blob = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return f"{blob}.{_sign(_secret(db), blob)}"


def verify(db: Database, token: str | None, password_fingerprint: str) -> bool:
    if not token or "." not in token:
        return False
    blob, signature = token.rsplit(".", 1)
    expected = _sign(_secret(db), blob)
    if not hmac.compare_digest(signature, expected):
        return False
    try:
        payload = json.loads(_unb64(blob))
    except (ValueError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    if payload.get("sub") != "web":
        return False
    if str(payload.get("rev")) != revision(db):
        return False
    if str(payload.get("fp") or "") != password_fingerprint:
        return False
    try:
        expires = int(payload.get("exp", 0))
    except (TypeError, ValueError):
        return False
    return expires > int(utcnow().timestamp())


def cookie_secure(request) -> bool:
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    return forwarded == "https" or request.url.scheme == "https"
