"""FDS port checked against the vectors of better-mi-fitness-sync (MIT)."""

from __future__ import annotations

import base64
import struct

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from mihp.xiaomi import fds

START = 1_794_838_080


def le(value: int) -> bytes:
    return struct.pack("<I", value & 0xFFFFFFFF)


def f32(value: float) -> bytes:
    return struct.pack("<f", value)


# --- keys / AES ---------------------------------------------------------------


def test_data_type_byte_and_key_material():
    assert fds.data_type_byte(22, fds.FILE_TYPE_GPS) == 218
    suffix = fds.sport_suffix("xiaomiwear_app", 1_784_279_686, 28, 22, fds.FILE_TYPE_GPS)
    left = suffix[:8]  # 6 bytes -> 8 base64 chars
    raw = base64.urlsafe_b64decode(left + "=" * (-len(left) % 4))
    assert raw == bytes([0x86, 0xF2, 0x59, 0x6A, 28, 0xDA])
    assert "=" not in suffix and "+" not in suffix and "/" not in suffix
    assert fds.server_key(suffix, 1_784_279_686).endswith("_1784279686")


def test_decrypt_round_trip_including_quoted_body():
    key = bytes((i * 17) & 0xFF for i in range(16))
    plain = b"mi-fitness-fds-gps-test-payload"
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(fds.FIXED_IV)).encryptor()
    cipher = enc.update(padded) + enc.finalize()
    object_key = base64.urlsafe_b64encode(key).decode().rstrip("=")
    body = base64.urlsafe_b64encode(cipher).decode()
    assert fds.decrypt_body(object_key, body) == plain
    assert fds.decrypt_body(object_key, f'"{body}"') == plain


# --- record files (proto 8 strength training, Smart Band 10 layout) ---------


def it_summary(version: int) -> bytes:
    size = 1 + (4 if version >= 4 else 0) + (6 if version >= 5 else 0)
    return b"\x7f" + bytes(size - 1)


def segment(bpm, seg_start, version, sample=lambda v: bytes([v, 0, 0, 0])):
    return le(len(bpm)) + le(seg_start) + it_summary(version) + b"".join(sample(v) for v in bpm)


def record(segments, version=3, validity=b"\xff\xbb"):
    return le(START) + bytes([4, version, 8, 0]) + validity + b"".join(segments)


def heart_rate(parsed):
    return [(ts, dims[fds.DIM_HEART_RATE]) for ts, dims in parsed.samples if dims.get(fds.DIM_HEART_RATE)]


def test_one_sample_per_second_keeps_raw_zero_readings():
    parsed = fds.parse_record(record([segment([0, 0, 89, 111, 156, 130], START, 3)]))
    assert parsed is not None
    assert len(parsed.samples) == 6
    assert heart_rate(parsed) == [(START + 2, 89), (START + 3, 111), (START + 4, 156), (START + 5, 130)]


def test_pause_starts_a_new_segment_with_a_gap():
    data = record([segment([100, 101, 102], START, 3), segment([90, 95], START + 603, 3)])
    assert heart_rate(fds.parse_record(data)) == [
        (START, 100), (START + 1, 101), (START + 2, 102), (START + 603, 90), (START + 604, 95),
    ]


def test_newer_versions_have_longer_it_summary():
    for version in (4, 5, 6):
        data = record([segment([100, 101], START, version)], version=version)
        assert heart_rate(fds.parse_record(data)) == [(START, 100), (START + 1, 101)], version


def test_dimensions_not_stored_take_no_space():
    data = record(
        [segment([100, 101], START, 3, sample=lambda v: bytes([v, 0]))], validity=b"\xff\x00"
    )
    assert heart_rate(fds.parse_record(data)) == [(START, 100), (START + 1, 101)]


def test_unknown_or_inexact_layout_is_rejected_not_guessed():
    good = record([segment([100, 101], START, 3)])
    assert fds.parse_record(good + b"\x00") is None  # trailing byte: not exact
    assert fds.parse_record(le(START) + bytes([4, 1, 99, 0]) + b"\x00" * 16) is None  # unknown proto


# --- GPS (classic) ------------------------------------------------------------

GPS_START = 1_700_000_000


def gps_header(version, flags=0xFF):
    return le(GPS_START) + bytes([0, version, 22, 0, flags])


def fix(second):
    return le(GPS_START + second) + f32(12.5) + f32(45.5)


def v2(second):
    return fix(second) + f32(3.5) + bytes([0x53, 0x02])


def test_gps_v2_all_fields_and_real_gaps():
    seconds = [s for s in range(40) if s not in range(17, 21)]
    points = fds.parse_gps(gps_header(2) + b"".join(v2(s) for s in seconds))
    assert [p.ts for p in points] == [GPS_START + s for s in seconds]
    p = points[0]
    assert (p.lon, p.lat, p.accuracy_m, p.speed_mps, p.gps_source) == (12.5, 45.5, 3.5, 3.7, 3)
    assert p.altitude_m is None and p.hdop is None


def test_gps_disabled_fields_still_occupy_space():
    points = fds.parse_gps(gps_header(2, 0xE4) + v2(0) + v2(1))
    assert len(points) == 2
    assert points[-1].accuracy_m is None and points[-1].speed_mps is None
    assert points[-1].gps_source == 3
    v3 = fds.parse_gps(gps_header(3, 0xE3) + v2(0) + f32(-5.0) + f32(1.5))
    assert len(v3) == 1 and v3[0].altitude_m == -5.0 and v3[0].hdop == 1.5


def test_gps_counted_and_malformed_bodies():
    data = gps_header(1) + le(2) + fix(1) + fix(2)
    assert len(fds.parse_gps(data)) == 2
    assert fds.parse_gps(gps_header(1) + le(3) + fix(0)) == []
    assert len(fds.parse_gps(gps_header(2) + v2(0) + b"\x01")) == 1
    assert len(fds.parse_gps(gps_header(1) + fix(1) + fix(2)[:7])) == 1
    assert len(fds.parse_gps(data + b"\x01\x02\x03")) == 2
    assert len(fds.parse_gps(gps_header(1) + le(2) + fix(1) + fix(2)[:5])) == 1
    assert fds.parse_gps(gps_header(2, 0xC0) + v2(0)) == []
    assert fds.parse_gps(gps_header(2)) == []


def test_gps_invalid_fixes_do_not_shift_or_fabricate():
    data = gps_header(2) + v2(-1) + v2(0) + v2(0) + v2(5) + v2(2) + v2(100_000)
    assert [p.ts for p in fds.parse_gps(data)] == [GPS_START, GPS_START + 5]


def test_gps_unknown_version_is_not_guessed():
    assert fds.parse_gps(gps_header(5) + b"\x00" * 40) is None


def test_trailing_empty_segment_is_skipped():
    # Real v5 ride files end with a zero-count segment repeating the start time.
    empty = le(0) + le(START) + it_summary(3)
    data = record([segment([100, 101], START, 3), empty])
    assert heart_rate(fds.parse_record(data)) == [(START, 100), (START + 1, 101)]
