"""Workout detail files (FDS): per-second samples and GPS tracks.

Protocol, key derivation and the *exact* binary layouts are ported from
better-mi-fitness-sync (MIT, Copyright (c) 2026 Ilyasa Fathur Rahman),
``miclient/.../fds`` and ``miclient/.../gps``. Its heuristic decoders (byte
scans that guess heart rate / pace / cadence from value ranges) are
deliberately NOT ported: this project never stores guessed values. A file
whose layout is not known exactly is kept as decrypted bytes only, so a
better parser can re-derive it later without another request.

Flow: ``POST /healthapp/service/gen_download_url`` (signed as
``/service/gen_download_url``) returns a presigned URL plus a per-object AES
key; the downloaded body is URL-safe base64 of AES-128-CBC ciphertext with a
fixed IV.
"""

from __future__ import annotations

import base64
import hashlib
import math
import struct
from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

FILE_TYPE_RECORD = 0
FILE_TYPE_REPORT = 1
FILE_TYPE_GPS = 2
FILE_TYPE_RECOVER = 3
DATA_TYPE_SPORT = 1
FIXED_IV = b"1234567887654321"

GEN_DOWNLOAD_PATH = "/healthapp/service/gen_download_url"
GEN_DOWNLOAD_SIGN_PATH = "/service/gen_download_url"

# Record-file dimension type ids with an established meaning. Every other
# dimension is still stored, by its numeric id, without a name.
DIM_HEART_RATE = 5
DIM_CALORIE_TICK = 2


# --- key derivation ----------------------------------------------------------


def _b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64url_decode(text: str) -> bytes:
    text = text.strip().strip('"')
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def data_type_byte(proto_type: int, file_type: int) -> int:
    return ((DATA_TYPE_SPORT << 7) + (proto_type << 2) + file_type) & 0xFF


def sport_suffix(sid: str, time_sec: int, tz_in_15min: int, proto_type: int, file_type: int) -> str:
    """``b64url(int32 time | tz | type byte) + "_" + b64url(sha1(sid))``."""
    key = struct.pack("<I", time_sec & 0xFFFFFFFF) + bytes(
        [tz_in_15min & 0xFF, data_type_byte(proto_type, file_type)]
    )
    return f"{_b64url_nopad(key)}_{_b64url_nopad(hashlib.sha1(sid.encode()).digest())}"


def server_key(suffix: str, time_sec: int) -> str:
    return f"{suffix}_{time_sec}"


def gen_download_payload(sid: str, time_sec: int, suffix: str) -> dict[str, Any]:
    return {"did": sid, "items": [{"timestamp": time_sec, "suffix": suffix}]}


def decrypt_body(object_key: str, body: str) -> bytes:
    key = _b64url_decode(object_key)
    if len(key) != 16:
        raise ValueError(f"AES key must be 16 bytes, got {len(key)}")
    ciphertext = _b64url_decode(body)
    if not ciphertext or len(ciphertext) % 16:
        raise ValueError("ciphertext length is not a multiple of 16")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(FIXED_IV)).decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded) + unpadder.finalize()


# --- record file (fileType 0): exact layouts ---------------------------------


@dataclass(frozen=True)
class Dim:
    type: int
    size: int = 1
    since: int = 1
    until: int = 10**9
    shift: int = 0
    mask: int = 0xFF


@dataclass(frozen=True)
class Fmt:
    four_dimension: bool
    validity_lens: dict[int, int]
    dims: tuple[Dim, ...]
    pause_initial: tuple[tuple[int, int], ...] = ()  # (byte count, since version)
    it_summary: tuple[tuple[int, int], ...] = ()
    per_second: bool = True


def _cal_nibble(since: int = 1) -> Dim:
    return Dim(DIM_CALORIE_TICK, 1, since, shift=4, mask=0xF)


_HR_CAL = (Dim(5), Dim(2))


def record_format(proto: int, version: int) -> Fmt | None:
    """Record layout for a sport proto/version, or None when not known exactly."""
    F, D = Fmt, Dim
    fmt: Fmt | None
    if proto in (1, 2, 4, 5, 15):
        fmt = F(True, {1: 2, 2: 2}, (_cal_nibble(), D(5), D(6), D(9)), ((4, 1),), ((1, 2),))
    elif proto == 3:
        fmt = F(
            True,
            {1: 2, 2: 2, 3: 2, 4: 2, 5: 3, 6: 4, 7: 5, 8: 5, 9: 6},
            (
                _cal_nibble(), D(5), D(9), D(40, since=3), D(44, 4, since=5), D(48, since=6),
                D(49, since=6), D(12, 2, since=6), D(57, 2, since=7), D(79, 2, since=9),
                D(80, 2, since=9),
            ),
            (),
            ((1, 2), (4, 4), (2, 7), (4, 8)),
        )
    elif proto == 6:
        fmt = F(True, {1: 2, 2: 2}, (D(2), D(5), D(6)), ((4, 1),), ((1, 2),))
    elif proto == 7:
        if version == 1:
            fmt = F(False, {1: 1}, _HR_CAL)
        else:
            fmt = F(
                True,
                {2: 2, 3: 2, 4: 2, 5: 3, 6: 4},
                (
                    _cal_nibble(2), D(5, since=2), D(9, since=2), D(23, since=2),
                    D(47, 2, since=5), D(51, 2, since=6), D(50, since=6),
                ),
                (),
                ((1, 3), (4, 4)),
            )
    elif proto in (8, 12, 16):
        if proto == 8 and version >= 3:
            fmt = F(
                True,
                {3: 2, 4: 2, 5: 2, 6: 2},
                (D(5, since=3), D(2, since=3), D(38, since=3), D(39, since=3)),
                (),
                ((1, 2), (4, 4), (2, 5), (2, 5), (2, 5)),
            )
        elif proto == 16:
            fmt = F(False, {1: 1, 2: 1, 3: 2, 4: 2, 5: 2, 6: 2}, _HR_CAL, (), ((1, 2),))
        elif proto == 8:
            fmt = F(False, {1: 1, 2: 1}, _HR_CAL, (), ((1, 2),))
        else:
            fmt = F(False, {1: 1, 2: 1, 3: 2, 4: 2, 5: 2, 6: 2}, _HR_CAL)
    elif proto in (9, 10):
        fmt = F(
            False,
            {1: 2, 2: 2, 3: 3},
            (
                D(-1), D(1, 4), D(11), D(12, 2), D(13, 2), D(9, 2), D(2, 2), D(16, 2), D(10, 2),
                D(17), D(18), D(19), D(20), D(21), D(22), D(3, 2, since=2), D(81, since=3),
                D(82, since=3), D(83, since=3), D(84, 2, since=3), D(85, 4, since=3),
                D(86, since=3),
            ),
            per_second=False,
        )
    elif proto == 11:
        fmt = F(True, {1: 1, 2: 1, 3: 2}, (_cal_nibble(), D(5), D(49, since=3)), (), ((1, 2),))
    elif proto == 13:
        fmt = F(
            True,
            {1: 2, 2: 2, 3: 2, 4: 2},
            (D(5), D(2), D(24, until=3), D(52, since=4)),
            (),
            ((1, 2), (4, 3)),
        )
    elif proto == 14:
        if version < 5:
            fmt = F(
                False,
                {1: 1, 2: 1, 3: 1, 4: 1},
                (D(5), D(2), D(35), D(36), D(37, since=2)),
                (),
                ((1, 3), (4, 4)),
            )
        else:
            fmt = F(
                True,
                {5: 3, 6: 3},
                (D(5, since=5), D(2, since=5), D(53, 2, since=5), D(36, since=5), D(37, since=5)),
                (),
                ((1, 3), (4, 4)),
            )
    elif proto == 18:
        fmt = F(True, {1: 2}, (D(5), D(2), D(29), D(9)))
    elif proto == 19:
        fmt = F(True, {1: 2}, (D(5), D(2), D(27), D(9)))
    elif proto == 20:
        fmt = F(
            False,
            {1: 1},
            (D(1, 4), D(2, 2), D(3, 2), D(31, 2), D(32, 2), D(33, 2), D(34, 2)),
            per_second=False,
        )
    elif proto == 21:
        fmt = F(
            True,
            {1: 2, 2: 3, 3: 3, 4: 3},
            (
                D(2), D(5), D(87, 4, since=4), D(88, 2, since=4), D(7, until=3), D(9, until=3),
                D(51, 2, since=2),
            ),
            ((1, 1), (4, 1)),
            ((4, 3), (4, 3), (2, 3), (2, 3), (1, 3)),
        )
    elif proto == 22:
        fmt = F(
            True,
            {1: 2, 2: 3, 3: 3, 4: 3, 5: 5, 6: 6, 7: 6, 8: 7, 9: 7},
            (
                _cal_nibble(), D(5), D(87, 4, since=9), D(6, 2, since=9), D(6, until=8),
                D(9, until=8), D(40, since=2), D(44, 4, since=4), D(48, since=5),
                D(49, since=5), D(12, 2, since=5), D(56, 2, since=6), D(57, 2, since=6),
                D(79, 2, since=8), D(80, 2, since=8),
            ),
            ((4, 1),),
            ((1, 1), (4, 3), (4, 6), (2, 6), (4, 7)),
        )
    elif proto == 23:
        fmt = F(
            True,
            {1: 2, 2: 2, 3: 3, 4: 3, 5: 3, 6: 3, 7: 4},
            (
                _cal_nibble(), D(5), D(87, 4, since=6), D(6, 2, since=6), D(6, until=5),
                D(9, until=5), D(51, 2, since=3), D(50, since=3),
            ),
            ((4, 1),),
            ((1, 1), (4, 2), (2, 4), (4, 5)),
        )
    elif proto == 24:
        fmt = F(True, {1: 2, 2: 2}, (D(5), D(2), D(7, until=1), D(87, 4, since=2)), ((4, 1),))
    elif proto == 25:
        fmt = F(
            True,
            {1: 2, 2: 2},
            (D(70), D(71, 2), D(72, 2), D(73, 2)),
            (),
            ((1, 1), (4, 1), (4, 1), (2, 1), (2, 1), (2, 1), (2, 2), (2, 2), (2, 2)),
        )
    elif proto == 26:
        fmt = F(False, {1: 1}, (D(5), D(2), D(39)))
    else:
        fmt = None
    if fmt is None or version not in fmt.validity_lens:
        return None
    return fmt


@dataclass
class RecordSamples:
    proto: int
    version: int
    # One entry per stored sample: (unix second, {dimension type: raw value}).
    samples: list[tuple[int, dict[int, int]]] = field(default_factory=list)
    per_second: bool = True


@dataclass
class _Layout:
    stride: int
    fields: list[tuple[int, int, int, int, int]]  # (type, offset, size, shift, mask)


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _layout(data: bytes, fmt: Fmt, version: int, validity_off: int) -> _Layout | None:
    validity_len = fmt.validity_lens[version]
    if validity_off + validity_len > len(data):
        return None
    stride = 0
    fields: list[tuple[int, int, int, int, int]] = []
    index = 0
    for dim in fmt.dims:
        if not (dim.since <= version <= dim.until):
            continue
        if fmt.four_dimension:
            byte_index = index // 2
            if byte_index >= validity_len:
                return None
            byte = data[validity_off + byte_index]
            nibble = (byte >> 4) if index % 2 == 0 else (byte & 0xF)
            index += 1
            stored = bool(nibble & 0x8)
            value_valid = bool(nibble & 0x4)
        else:
            stored = True
            if dim.type >= 0:
                byte_index = index // 8
                if byte_index >= validity_len:
                    return None
                value_valid = bool(data[validity_off + byte_index] & (1 << (7 - index % 8)))
                index += 1
            else:
                value_valid = False
        if not stored:
            continue
        if value_valid and dim.type >= 0:
            fields.append((dim.type, stride, dim.size, dim.shift, dim.mask if dim.size == 1 else 0))
        stride += dim.size
    if stride == 0:
        return None
    return _Layout(stride, fields)


def _read_field(data: bytes, offset: int, size: int, shift: int, mask: int) -> int:
    if size == 1:
        return (data[offset] >> shift) & mask
    if size == 2:
        return struct.unpack_from("<H", data, offset)[0]
    if size == 4:
        return struct.unpack_from("<I", data, offset)[0]
    return int.from_bytes(data[offset : offset + size], "little")


def _parse_segments(
    data: bytes,
    offset: int,
    fmt: Fmt,
    version: int,
    validity_off: int,
    max_segments: int,
    state: dict[str, Any],
    out: list[tuple[int, dict[int, int]]],
) -> int | None:
    layout = _layout(data, fmt, version, validity_off)
    if layout is None:
        return None
    pause_len = sum(size for size, since in fmt.pause_initial if since <= version)
    summary_len = sum(size for size, since in fmt.it_summary if since <= version)
    header = pause_len + 8 + summary_len
    segments = 0
    while offset < len(data) and segments < max_segments:
        if offset + header > len(data):
            return None
        count = _u32(data, offset + pause_len)
        seg_start = _u32(data, offset + pause_len + 4)
        if count == 0:
            # Empty segment (seen at the end of real v5 ride files, repeating the
            # first start time). It holds no samples, so it is skipped rather
            # than failing the time-order check.
            offset += header
            segments += 1
            continue
        if seg_start > 1_000_000_000:
            start = seg_start
        elif not state["seen"] and state["file_start"] > 1_000_000_000:
            start = state["file_start"]
        else:
            return None
        if start < state["prev_end"]:
            return None
        samples_off = offset + header
        if count * layout.stride > len(data) - samples_off:
            return None
        for i in range(count):
            base = samples_off + i * layout.stride
            out.append(
                (
                    start + i,
                    {
                        ftype: _read_field(data, base + foff, fsize, fshift, fmask)
                        for ftype, foff, fsize, fshift, fmask in layout.fields
                    },
                )
            )
        state["prev_end"] = start + count
        state["total"] += count
        state["seen"] = True
        offset = samples_off + count * layout.stride
        segments += 1
    return offset if segments else None


def parse_record(data: bytes, session_start: int = 0) -> RecordSamples | None:
    """Exact parse of a record file; None unless every byte is accounted for."""
    if len(data) < 8:
        return None
    version, proto = data[5], data[6]
    header_start = _u32(data, 0)
    state = {
        "file_start": header_start if header_start > 1_000_000_000 else session_start,
        "prev_end": 0,
        "total": 0,
        "seen": False,
    }
    out: list[tuple[int, dict[int, int]]] = []
    per_second = True
    if proto == 17:  # triathlon: one sub-record per leg
        if version not in (1, 2):
            return None
        offset: int | None = 8
        while offset is not None and offset < len(data):
            if offset + 2 > len(data):
                return None
            sub_type, sub_version = data[offset], data[offset + 1]
            sub_proto = {0: 10, 1: 23 if version >= 2 else 6, 2: 22 if version >= 2 else 1}.get(sub_type)
            if sub_proto is None:
                return None
            fmt = record_format(sub_proto, sub_version)
            if fmt is None:
                return None
            body = offset + 2 + fmt.validity_lens[sub_version]
            if body > len(data):
                return None
            per_second = per_second and fmt.per_second
            offset = _parse_segments(data, body, fmt, sub_version, offset + 2, 1, state, out)
        consumed = offset
    else:
        fmt = record_format(proto, version)
        if fmt is None:
            return None
        per_second = fmt.per_second
        consumed = _parse_segments(
            data, 8 + fmt.validity_lens[version], fmt, version, 8, 10**9, state, out
        )
    if consumed != len(data) or state["total"] == 0:
        return None
    return RecordSamples(proto=proto, version=version, samples=out, per_second=per_second)


# --- GPS file (fileType 2): classic versions 1-3 -----------------------------


@dataclass
class GpsPoint:
    ts: int
    lon: float
    lat: float
    accuracy_m: float | None = None
    speed_mps: float | None = None
    gps_source: int | None = None
    altitude_m: float | None = None
    hdop: float | None = None


_GPS_STRIDE = {1: 12, 2: 18, 3: 26}


def _f32(data: bytes, offset: int) -> float:
    return struct.unpack_from("<f", data, offset)[0]


def parse_gps(data: bytes) -> list[GpsPoint] | None:
    """Classic GPS (versions 1-3). None when the version is not known exactly."""
    if len(data) < 9:
        return None
    start_time = _u32(data, 0)
    version = data[5]
    stride = _GPS_STRIDE.get(version)
    if stride is None:
        return None
    valid_byte = data[8]
    valid = [bool(valid_byte & (1 << (7 - i))) for i in range(8)]
    if valid_byte == 0 or not (valid[0] and valid[1] and valid[2]):
        return []
    body = 9
    length = len(data) - body
    counted = length - 4
    has_count = False
    if counted >= 0:
        complete = counted // stride
        count = _u32(data, body)
        has_count = count == complete or (counted % stride != 0 and count == complete + 1)
    offset = body + 4 if has_count else body
    points: list[GpsPoint] = []
    while offset + stride <= len(data):
        ts = _u32(data, offset)
        lon, lat = _f32(data, offset + 4), _f32(data, offset + 8)
        row_ok = (
            start_time <= ts <= start_time + 86_400
            and (not points or ts > points[-1].ts)
            and -180 <= lon <= 180
            and -90 <= lat <= 90
            and not (lon == 0 and lat == 0)
        )
        if row_ok:
            packed = struct.unpack_from("<H", data, offset + 16)[0] if version >= 2 else None

            def opt(index: int, pos: int) -> float | None:
                if valid[index] and pos + 4 <= stride:
                    value = _f32(data, offset + pos)
                    return value if math.isfinite(value) else None
                return None

            accuracy = opt(3, 12)
            hdop = opt(7, 22)
            points.append(
                GpsPoint(
                    ts=ts,
                    lon=round(lon, 7),
                    lat=round(lat, 7),
                    accuracy_m=accuracy if accuracy is not None and accuracy >= 0 else None,
                    speed_mps=(packed >> 4) / 10 if packed is not None and valid[4] else None,
                    gps_source=packed & 0xF if packed is not None and valid[5] else None,
                    altitude_m=opt(6, 18),
                    hdop=hdop if hdop is not None and hdop >= 0 else None,
                )
            )
        offset += stride
    return points
