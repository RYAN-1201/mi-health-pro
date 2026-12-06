"""Xiaomi cloud signing primitives.

All of this mirrors the wire format used by the official Mi Fitness client:
an RC4 stream keyed by ``SHA256(ssecurity ‖ nonce)`` with the first 1024 bytes
of keystream discarded, and a SHA-1 based request signature.
"""

from __future__ import annotations

import base64
import hashlib
import os
import struct
import time

NONCE_BUCKET_SECONDS = 60
RC4_DROP = 1024


def gen_nonce(now_ms: int | None = None) -> bytes:
    """8 random bytes + big-endian minute counter (12 bytes total)."""
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    return os.urandom(8) + struct.pack(">I", (now_ms // 1000) // NONCE_BUCKET_SECONDS)


def signed_nonce(ssecurity: bytes, nonce: bytes) -> bytes:
    return hashlib.sha256(ssecurity + nonce).digest()


def signature(method: str, path: str, values: dict[str, str], key: bytes) -> str:
    """base64(SHA1("METHOD&path&data=…[&rc4_hash__=…]&" + base64(key)))."""
    parts = [method.upper(), path, "data=" + values["data"]]
    if "rc4_hash__" in values:
        parts.append("rc4_hash__=" + values["rc4_hash__"])
    parts.append(base64.b64encode(key).decode())
    return base64.b64encode(hashlib.sha1("&".join(parts).encode()).digest()).decode()


def _rc4_stream(key: bytes, payload: bytes) -> bytes:
    """Pure-python RC4 with the 1024-byte drop applied first."""
    state = list(range(256))
    j = 0
    key_len = len(key)
    for i in range(256):
        j = (j + state[i] + key[i % key_len]) & 0xFF
        state[i], state[j] = state[j], state[i]

    i = 0
    j = 0
    for _ in range(RC4_DROP):
        i = (i + 1) & 0xFF
        j = (j + state[i]) & 0xFF
        state[i], state[j] = state[j], state[i]

    out = bytearray(len(payload))
    for index, byte in enumerate(payload):
        i = (i + 1) & 0xFF
        j = (j + state[i]) & 0xFF
        state[i], state[j] = state[j], state[i]
        out[index] = byte ^ state[(state[i] + state[j]) & 0xFF]
    return bytes(out)


def _native_rc4() -> object | None:
    """Use the compiled cipher when the installed cryptography build still has it."""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher

        try:  # cryptography >= 43 moved ARC4 here
            from cryptography.hazmat.decrepit.ciphers.algorithms import ARC4
        except ImportError:  # pragma: no cover - older builds
            from cryptography.hazmat.primitives.ciphers.algorithms import ARC4
    except Exception:  # pragma: no cover - optional acceleration
        return None

    def crypt(key: bytes, payload: bytes) -> bytes:
        encryptor = Cipher(ARC4(key), mode=None).encryptor()
        encryptor.update(bytes(RC4_DROP))
        return encryptor.update(payload) + encryptor.finalize()

    # RFC 6229 §2, 256-bit key 1 keystream at offset 1024. Verify before trusting.
    probe_key = bytes(range(1, 33))
    expected = "7fec5bfd9f9b89ce6548309092d7e958"
    try:
        if crypt(probe_key, bytes(16)).hex() == expected:
            return crypt
    except Exception:  # pragma: no cover
        return None
    return None


_NATIVE = _native_rc4()


def rc4_crypt(key: bytes, payload: bytes) -> bytes:
    if _NATIVE is not None:
        try:
            return _NATIVE(key, payload)  # type: ignore[operator]
        except Exception:  # pragma: no cover - fall back to the pure path
            pass
    return _rc4_stream(key, payload)


def encrypt_b64(key: bytes, text: str) -> str:
    return base64.b64encode(rc4_crypt(key, text.encode())).decode()


def decrypt_b64(key: bytes, payload: str) -> bytes:
    return rc4_crypt(key, base64.b64decode(payload))


def parse_login_body(text: str) -> dict:
    """Xiaomi wraps JSON with an ``&&&START&&&`` prefix on passport endpoints."""
    prefix = "&&&START&&&"
    if text.startswith(prefix):
        text = text[len(prefix) :]
    import json

    return json.loads(text)
