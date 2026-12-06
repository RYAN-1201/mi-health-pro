"""Request dependencies: service access and optional API-key auth."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from .. import session as session_mod
from ..config import Settings
from ..db import Database
from ..security import hash_api_key
from ..services.query import QueryService
from ..services.sync import SyncEngine
from ..xiaomi.auth import AuthManager


@dataclass(frozen=True)
class Principal:
    name: str
    scopes: frozenset[str]

    def require(self, scope: str) -> None:
        if scope not in self.scopes:
            raise HTTPException(status_code=403, detail=f"API key is missing the '{scope}' scope")



def get_db(request: Request) -> Database:
    return request.app.state.db


def get_query(request: Request) -> QueryService:
    return request.app.state.query


def get_engine(request: Request) -> SyncEngine:
    return request.app.state.engine


def get_auth(request: Request) -> AuthManager:
    return request.app.state.auth


def _raw_key(request: Request) -> str | None:
    header = request.headers.get("x-api-key")
    if header:
        return header.strip()
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def current_principal(request: Request, db: Database = Depends(get_db)) -> Principal:
    settings: Settings = request.app.state.settings
    raw = _raw_key(request)
    if raw:
        row = db.find_api_key(hash_api_key(raw))
        if row is not None:
            db.touch_api_key(row["id"])
            scopes = frozenset(
                scope.strip() for scope in str(row["scopes"]).split(",") if scope.strip()
            )
            return Principal(name=str(row["name"]), scopes=scopes)

        # MCP/OAuth clients send the same header; accept a bearer access token.
        verified = request.app.state.oauth.verify_access_token(raw)
        if verified is not None:
            return Principal(name=f"oauth:{verified['client_id']}", scopes=verified["scopes"])

        raise HTTPException(status_code=401, detail="invalid credential")

    # Browser session created by the password gate.
    password = request.app.state.admin_password or ""
    if session_mod.verify(
        db, request.cookies.get(session_mod.COOKIE_NAME), session_mod.fingerprint(password)
    ):
        return Principal(name="web", scopes=frozenset({"read", "sync", "admin"}))

    if settings.require_auth:
        raise HTTPException(status_code=401, detail="login required")
    # Local single-user mode: full access without a key.
    return Principal(name="local", scopes=frozenset({"read", "sync", "admin"}))
