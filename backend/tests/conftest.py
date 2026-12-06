from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mihp.config import Settings  # noqa: E402
from mihp.db import Database  # noqa: E402
from mihp.security import CredentialCipher  # noqa: E402
from mihp.xiaomi.auth import AuthManager  # noqa: E402


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        master_key="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
        backfill_days=30,
        chunk_days=7,
        rate_per_minute=600,
        retry_attempts=2,
        timezone="Asia/Shanghai",
    )


@pytest.fixture
def db(settings: Settings) -> Database:
    database = Database(settings.db_path)
    database.init()
    return database


@pytest.fixture
def auth(settings: Settings, db: Database) -> AuthManager:
    cipher = CredentialCipher(settings.resolve_master_key())
    return AuthManager(settings, db, cipher)


@pytest.fixture
def cipher(settings: Settings) -> CredentialCipher:
    return CredentialCipher(settings.resolve_master_key())
