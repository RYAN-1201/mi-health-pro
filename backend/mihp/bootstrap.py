"""Shared service construction so api / worker / mcp wire up identically."""

from __future__ import annotations

from .config import Settings
from .db import Database
from .security import CredentialCipher
from .services.sync import SyncEngine
from .xiaomi.auth import AuthManager
from .xiaomi.client import MiCloudClient


def build_services(settings: Settings):
    settings.ensure_dirs()
    db = Database(settings.db_path)
    cipher = CredentialCipher(settings.resolve_master_key())
    auth = AuthManager(settings, db, cipher)
    client = MiCloudClient(settings, auth)
    engine = SyncEngine(settings, db, auth, client)
    return db, auth, client, engine
