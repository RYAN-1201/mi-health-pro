from __future__ import annotations

import base64
import json

from mihp.xiaomi.crypto import (
    decrypt_b64,
    encrypt_b64,
    gen_nonce,
    parse_login_body,
    rc4_crypt,
    signature,
    signed_nonce,
)


def test_rc4_matches_rfc6229_offset_1024():
    # RFC 6229 §2, 256-bit key 1, keystream at offset 1024 (the drop Xiaomi uses).
    key = bytes(range(1, 33))
    assert rc4_crypt(key, bytes(16)).hex() == "7fec5bfd9f9b89ce6548309092d7e958"


def test_rc4_roundtrip_is_lossless_for_utf8():
    key = b"0123456789abcdef0123456789abcdef"
    text = '{"bpm":72,"note":"恢复良好 ✓"}'
    assert decrypt_b64(key, encrypt_b64(key, text)).decode() == text


def test_nonce_is_twelve_bytes_with_minute_counter():
    nonce = gen_nonce(now_ms=1_700_000_000_000)
    assert len(nonce) == 12
    expected = (1_700_000_000_000 // 1000) // 60
    assert int.from_bytes(nonce[8:], "big") == expected


def test_signature_is_deterministic_and_covers_rc4_hash():
    key = b"\x01" * 32
    values = {"data": "abc", "rc4_hash__": "def"}
    first = signature("POST", "/app/v1/data/get_fitness_data_by_time", values, key)
    second = signature("POST", "/app/v1/data/get_fitness_data_by_time", values, key)
    assert first == second
    without_hash = signature("POST", "/app/v1/data/get_fitness_data_by_time", {"data": "abc"}, key)
    assert without_hash != first


def test_signed_nonce_is_sha256_of_security_and_nonce():
    import hashlib

    security = b"secret"
    nonce = b"nonce"
    assert signed_nonce(security, nonce) == hashlib.sha256(security + nonce).digest()


def test_parse_login_body_strips_prefix():
    payload = {"code": 0, "userId": 123, "ssecurity": base64.b64encode(b"x" * 16).decode()}
    text = "&&&START&&&" + json.dumps(payload)
    assert parse_login_body(text) == payload
    assert parse_login_body(json.dumps(payload)) == payload
