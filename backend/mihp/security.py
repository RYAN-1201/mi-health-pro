"""Credential encryption and API key hashing."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken


class SecurityError(RuntimeError):
    pass


class CredentialCipher:
    """Fernet wrapper that keeps the master key out of the database."""

    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        except (ValueError, TypeError) as exc:  # noqa: TRY003
            raise SecurityError(
                "MIHP_MASTER_KEY must be a urlsafe base64-encoded 32-byte Fernet key"
            ) from exc

    def encrypt_json(self, payload: dict) -> str:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        return self._fernet.encrypt(raw).decode()

    def decrypt_json(self, token: str) -> dict:
        try:
            raw = self._fernet.decrypt(token.encode())
        except (InvalidToken, ValueError) as exc:
            raise SecurityError(
                "stored Xiaomi credentials cannot be decrypted; check MIHP_MASTER_KEY"
            ) from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:  # pragma: no cover - corrupted store
            raise SecurityError("credential payload is not valid JSON") from exc
        if not isinstance(data, dict):
            raise SecurityError("credential payload has an unexpected shape")
        return data


@dataclass(frozen=True)
class IssuedKey:
    plaintext: str
    prefix: str
    digest: str


def issue_api_key() -> IssuedKey:
    raw = "mihp_" + secrets.token_urlsafe(32)
    return IssuedKey(plaintext=raw, prefix=raw[:12], digest=hash_api_key(raw))


def hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


