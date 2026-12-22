"""Workout detail files: fetch what is missing, parse what is known exactly.

Each workout can have a record file (per-second samples), a GPS file and a
recovery-heart-rate file. The decrypted bytes are always kept; samples and
track points are derived from them and can be rebuilt offline with
:func:`reparse_workout_files`.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from ..db import Database, parse_json_column
from ..timeutil import iso_utc, parse_dt
from ..xiaomi import fds
from ..xiaomi.client import MiCloudClient, MiRateLimitError

logger = logging.getLogger(__name__)

FILE_TYPES = (fds.FILE_TYPE_RECORD, fds.FILE_TYPE_GPS, fds.FILE_TYPE_RECOVER)
MAX_ATTEMPTS = 3
PER_RUN = 15  # workouts per sync run; history fills in over successive runs
HR_RANGE = range(30, 231)
PHONE_SID_PREFIX = "hlth.gen_"


def _nonblank(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _extract_fds_params(
    workout: dict[str, Any],
) -> tuple[tuple[str, int, int, int] | None, list[str]]:
    raw_details = parse_json_column(workout.get("details"))
    details = raw_details if isinstance(raw_details, dict) else {}

    did = _nonblank(details.get("did"))
    raw_sid = _nonblank(details.get("sid"))
    if did is not None:
        sid: str | None = did
    elif raw_sid is not None and not raw_sid.startswith(PHONE_SID_PREFIX):
        sid = raw_sid
    else:
        sid = None

    start = _as_int(details.get("start_time"))
    if start is None or start <= 0:
        start = _as_int(details.get("time"))
    if start is None or start <= 0:
        dt = parse_dt(workout.get("start_at"))
        start = int(dt.timestamp()) if dt else None

    tz = _as_int(details.get("timezone"))
    proto = _as_int(details.get("proto_type"))
    if proto is None:
        proto = _as_int(details.get("sport_type"))

    missing: list[str] = []
    if sid is None:
        if raw_sid is not None and raw_sid.startswith(PHONE_SID_PREFIX):
            missing.append("did/sid(phone-mirror)")
        else:
            missing.append("did/sid")
    if start is None:
        missing.append("start_time")
    if tz is None:
        missing.append("timezone")
    if proto is None:
        missing.append("proto_type")

    if missing:
        return None, missing
    assert sid is not None and start is not None and tz is not None and proto is not None
    return (sid, start, tz, proto), []


def fds_params(workout: dict[str, Any]) -> tuple[str, int, int, int] | None:
    """(sid, start second, timezone in 15-min units, proto type) for a workout row."""
    params, _ = _extract_fds_params(workout)
    return params


def _iso(second: int) -> str:
    return iso_utc(datetime.fromtimestamp(second, UTC))


def store_parsed(db: Database, user_id: str, workout_id: str, file_type: int, data: bytes, start: int) -> bool:
    """Derive samples / track from a file. False when the layout is not known exactly."""
    if file_type == fds.FILE_TYPE_RECORD:
        parsed = fds.parse_record(data, start)
        if parsed is None or not parsed.per_second:
            return False
        rows = []
        for second, dims in parsed.samples:
            bpm = dims.get(fds.DIM_HEART_RATE)
            rows.append(
                (
                    _iso(second),
                    bpm if bpm in HR_RANGE else None,
                    dims.get(fds.DIM_CALORIE_TICK),
                    json.dumps({str(k): v for k, v in sorted(dims.items())}, separators=(",", ":")),
                )
            )
        db.replace_workout_samples(user_id, workout_id, rows)
        return True
    if file_type == fds.FILE_TYPE_GPS:
        points = fds.parse_gps(data)
        if points is None:
            return False
        db.replace_workout_track(
            user_id,
            workout_id,
            [
                (
                    _iso(p.ts), p.lat, p.lon, p.altitude_m, p.speed_mps, p.accuracy_m, p.hdop,
                    p.gps_source,
                )
                for p in points
            ],
        )
        return True
    return False  # recovery file: kept as bytes, no exact layout known


def _needs_fetch(state: dict[str, Any] | None) -> bool:
    if state is None:
        return True
    return state["status"] == "error" and int(state["attempts"]) < MAX_ATTEMPTS


async def fetch_missing(
    db: Database, client: MiCloudClient, user_id: str, limit: int = PER_RUN
) -> dict[str, int]:
    """Fetch detail files for the newest workouts that do not have them yet."""
    stats = {"workouts": 0, "files": 0, "missing": 0, "errors": 0}
    workouts = db.query(
        "SELECT id, workout_id, start_at, details FROM workouts WHERE user_id = ? ORDER BY start_at DESC",
        (user_id,),
    )
    for workout in workouts:
        if stats["workouts"] >= limit:
            break
        states = db.workout_file_states(user_id, workout["id"])
        todo = [ft for ft in FILE_TYPES if _needs_fetch(states.get(ft))]
        if not todo:
            continue
        params, missing = _extract_fds_params(workout)
        if params is None:
            logger.warning(
                "跳过运动明细下载：workout=%s (%s) 缺少参数 %s",
                workout.get("id") or workout.get("workout_id"),
                workout.get("start_at") or "unknown",
                ", ".join(missing),
            )
            continue
        sid, start, tz, proto = params
        stats["workouts"] += 1
        for file_type in todo:
            try:
                data = await client.fetch_sport_file(sid, start, tz, proto, file_type)
            except MiRateLimitError:
                logger.info("运动明细下载触发限流，下次同步继续")
                return stats
            except Exception as exc:  # noqa: BLE001 - one file must not stop the rest
                db.save_workout_file(user_id, workout["id"], file_type, "error", error=str(exc)[:300])
                stats["errors"] += 1
                continue
            if data is None:
                db.save_workout_file(user_id, workout["id"], file_type, "missing")
                stats["missing"] += 1
                continue
            db.save_workout_file(user_id, workout["id"], file_type, "ok", data=data)
            store_parsed(db, user_id, workout["id"], file_type, data, start)
            stats["files"] += 1
    return stats


def reparse_workout_files(db: Database) -> dict[str, int]:
    """Rebuild samples / track from stored files (no cloud requests)."""
    stats = {"files": 0, "parsed": 0}
    rows = db.query(
        "SELECT f.user_id, f.workout_id, f.file_type, f.data, w.start_at, w.details "
        "FROM workout_files f JOIN workouts w ON w.user_id = f.user_id AND w.id = f.workout_id "
        "WHERE f.status = 'ok' AND f.data IS NOT NULL"
    )
    for row in rows:
        stats["files"] += 1
        params = fds_params(row)
        start = params[1] if params else 0
        if store_parsed(db, row["user_id"], row["workout_id"], int(row["file_type"]), bytes(row["data"]), start):
            stats["parsed"] += 1
    return stats
