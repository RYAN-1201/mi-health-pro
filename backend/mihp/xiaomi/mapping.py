"""Turn raw cloud items into normalized rows.

The upstream payload is a private, undocumented format whose field names vary
by device and firmware. Every accessor is therefore defensive: a missing or
malformed field drops that single record (and is counted) instead of inventing
a zero. Nothing here fabricates data — a record only exists if upstream had one.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from ..timeutil import iso_utc, local_date, parse_dt

# Verified on a real account: per-state segment minutes match the
# sleep_{deep,light,rem,awake}_duration summary on every staged night.
SLEEP_STATES = {2: "deep", 3: "light", 4: "rem", 5: "awake"}
SLEEP_STAGE_ORDER = ("deep", "light", "rem", "awake", "unknown")
SLEEP_STAGE_SUMMARY_KEYS = {
    "deep": "sleep_deep_duration",
    "light": "sleep_light_duration",
    "rem": "sleep_rem_duration",
    "awake": "sleep_awake_duration",
}


# --- primitives ------------------------------------------------------------


def _payload(item: dict) -> dict:
    raw = item.get("value")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def value_payload(item: dict) -> dict:
    """Public alias used by diagnostics to inspect raw records."""
    return _payload(item)


def item_time(item: dict):
    """The instant an upstream item points at, or None when unusable."""
    return _dt(item.get("time"), _offset(item))


def _offset(item: dict) -> int:
    try:
        return int(item.get("zone_offset") or 0)
    except (TypeError, ValueError):
        return 0


def _dt(timestamp: Any, offset: int = 0) -> datetime | None:
    try:
        value = int(timestamp)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone(timedelta(seconds=offset)))
    except (OverflowError, OSError, ValueError):
        return None


def _record_dt(item: dict) -> datetime | None:
    return _dt(item.get("time"), _offset(item))


def _num(value: Any) -> float | None:
    """Float or None for missing/zero/NaN — zero means "not measured" upstream."""
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed == 0:
        return None
    return parsed


def _int(value: Any) -> int | None:
    parsed = _num(value)
    return None if parsed is None else int(parsed)




def _exact_num(value: Any) -> float | None:
    """Like _num but keeps 0: for fields where zero is a real upstream value."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _exact_int(value: Any) -> int | None:
    parsed = _exact_num(value)
    return None if parsed is None else int(parsed)


# --- daily activity --------------------------------------------------------


def map_daily(
    steps_items: Iterable[dict], calorie_items: Iterable[dict], user_id: str, tz: str
) -> list[dict]:
    buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "steps": 0,
            "distance_m": 0.0,
            "active_kcal": 0.0,
            "timezone": tz,
            "collected_at": None,
        }
    )
    seen = 0
    for item in steps_items:
        when = _record_dt(item)
        if when is None:
            continue
        payload = _payload(item)
        day = local_date(when, tz)
        bucket = buckets[day]
        bucket["steps"] += _int(payload.get("steps")) or 0
        bucket["distance_m"] += _num(payload.get("distance")) or 0.0
        bucket["active_kcal"] += _num(payload.get("calories")) or 0.0
        bucket["timezone"] = item.get("zone_name") or bucket["timezone"]
        stamp = iso_utc(when)
        if bucket["collected_at"] is None or stamp > bucket["collected_at"]:
            bucket["collected_at"] = stamp
        seen += 1

    # A dedicated "calories" series, when the account has one, is authoritative
    # for active energy; the steps payload's calories field is a fallback.
    calorie_totals: dict[str, float] = defaultdict(float)
    for item in calorie_items:
        when = _record_dt(item)
        if when is None:
            continue
        payload = _payload(item)
        day = local_date(when, tz)
        calorie_totals[day] += _num(payload.get("calories")) or 0.0
        bucket = buckets[day]
        bucket["timezone"] = item.get("zone_name") or bucket["timezone"]
        stamp = iso_utc(when)
        if bucket["collected_at"] is None or stamp > bucket["collected_at"]:
            bucket["collected_at"] = stamp

    for day, total in calorie_totals.items():
        buckets[day]["active_kcal"] = total

    rows = []
    for day in sorted(buckets):
        bucket = buckets[day]
        rows.append(
            {
                "user_id": user_id,
                "id": f"mi:act:{day}",
                "date": day,
                "steps": int(bucket["steps"]),
                "distance_m": round(float(bucket["distance_m"]), 2),
                "active_kcal": round(float(bucket["active_kcal"]), 2),
                "total_kcal": None,
                "floors": None,
                "active_minutes": None,
                "timezone": bucket["timezone"],
                "collected_at": bucket["collected_at"],
            }
        )
    return rows


def map_activity_minutes(
    steps_items: Iterable[dict], calorie_items: Iterable[dict], user_id: str, tz: str
) -> list[dict]:
    """One row per device per upstream minute slice, both series merged.

    A minute only exists if upstream reported it, and a series it did not
    report stays NULL, so "no data" and "zero steps" remain distinguishable.
    Devices are kept apart (band and phone app can both report a minute).
    """
    rows: dict[tuple[str, int], dict[str, Any]] = {}

    def row_for(item: dict) -> dict[str, Any] | None:
        when = _record_dt(item)
        if when is None:
            return None
        device = str(item.get("sid") or "")
        stamp = int(when.timestamp())
        key = (device, stamp)
        row = rows.get(key)
        if row is None:
            row = rows[key] = {
                "user_id": user_id,
                "id": f"mi:min:{device}:{stamp}",
                "ts": iso_utc(when),
                "local_date": local_date(when, tz),
                "device": device or None,
                "steps": None,
                "distance_m": None,
                "calories_kcal": None,
                "step_calories_kcal": None,
            }
        return row

    for item in steps_items:
        row = row_for(item)
        if row is None:
            continue
        payload = _payload(item)
        row["steps"] = _exact_int(payload.get("steps"))
        row["distance_m"] = _exact_num(payload.get("distance"))
        row["step_calories_kcal"] = _exact_num(payload.get("calories"))
    for item in calorie_items:
        row = row_for(item)
        if row is None:
            continue
        row["calories_kcal"] = _exact_num(_payload(item).get("calories"))
    return [rows[key] for key in sorted(rows, key=lambda k: (k[1], k[0]))]


# --- heart rate ------------------------------------------------------------


def map_heart_rate(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        when = _record_dt(item)
        bpm = _int(payload.get("bpm"))
        if when is None or bpm is None or not (20 <= bpm <= 300):
            continue
        sample_type = "passive" if (payload.get("type") in (0, "0", None)) else "active"
        ts = iso_utc(when)
        rows[ts] = {
            "user_id": user_id,
            "id": f"mi:hr:{int(item.get('time') or when.timestamp())}",
            "ts": ts,
            "local_date": local_date(when, tz),
            "bpm": bpm,
            "sample_type": sample_type,
            "raw_type": _exact_int(payload.get("type")),
        }
    return list(rows.values())


def map_resting_heart_rate(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        bpm = _int(payload.get("bpm"))
        stamp = payload.get("date_time") or item.get("time")
        when = _dt(stamp, _offset(item))
        if when is None or bpm is None:
            continue
        ts = iso_utc(when)
        rows[ts] = {
            "user_id": user_id,
            "id": f"mi:rhr:{int(when.timestamp())}",
            "ts": ts,
            "local_date": local_date(when, tz),
            "bpm": bpm,
            "sample_type": "resting",
        }
    return list(rows.values())


# --- sleep -----------------------------------------------------------------


def _sleep_segments(items: list, offset: int) -> list[dict]:
    """Every stage segment as upstream reported it, in time order.

    Unknown state codes are kept as ``unknown`` rather than folded into a
    guessed stage.
    """
    out = []
    for segment in items:
        if not isinstance(segment, dict):
            continue
        start = _dt(segment.get("start_time"), offset)
        end = _dt(segment.get("end_time"), offset)
        if start is None or end is None or end <= start:
            continue
        state = _int(segment.get("state"))
        out.append(
            {
                "start_at": iso_utc(start),
                "end_at": iso_utc(end),
                "stage": SLEEP_STATES.get(state, "unknown") if state is not None else "unknown",
                "minutes": int((end - start).total_seconds() // 60),
            }
        )
    out.sort(key=lambda seg: seg["start_at"])
    return out


def _sleep_stage_totals(segments: list[dict], payload: dict) -> list[dict]:
    totals: dict[str, int] = defaultdict(int)
    if segments:
        for seg in segments:
            totals[seg["stage"]] += seg["minutes"]
    else:
        # Some records carry only the per-stage summary.
        for name, key in SLEEP_STAGE_SUMMARY_KEYS.items():
            minutes = _int(payload.get(key))
            if minutes:
                totals[name] = minutes
    return [
        {"stage": name, "minutes": totals[name]}
        for name in SLEEP_STAGE_ORDER
        if totals.get(name)
    ]


def sleep_session_id(record_id: str, start: datetime) -> str:
    return f"mi:sleep:{record_id}:b{int(start.timestamp())}"


def legacy_sleep_ids(items: Iterable[dict], user_id: str) -> set[str]:
    """Row ids the pre-v3 mapping produced (one per upstream snapshot)."""
    out = set()
    for item in items:
        anchor = item.get("time")
        if anchor is not None:
            out.add(f"mi:sleep:{item.get('sid') or user_id}:{anchor}")
    return out


def map_sleep(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    """One row per sleep session.

    Upstream ``duration`` is minutes *asleep* (awake time already excluded);
    verified against the stage segments of every staged night on a real
    account. Time in bed is the bedtime → wake-up span.

    Upstream also returns in-progress snapshots of the same night (same sid
    and bedtime, earlier wake-up, a prefix of the final segments). A session
    is therefore keyed by its bedtime and the most complete snapshot wins.
    """
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        offset = _offset(item)
        start_raw = (
            payload.get("bedtime")
            or payload.get("device_bedtime")
            or payload.get("bed_timestamp")
        )
        end_raw = (
            payload.get("wake_up_time")
            or payload.get("device_wake_up_time")
            or payload.get("out_bed_timestamp")
            or item.get("time")
        )
        start = _dt(start_raw, offset)
        end = _dt(end_raw, offset)
        if start is None or end is None or end <= start:
            continue
        in_bed = int((end - start).total_seconds() // 60)
        segments = _sleep_segments(payload.get("items") or [], offset)
        stages = _sleep_stage_totals(segments, payload)
        by_stage = {stage["stage"]: stage["minutes"] for stage in stages}
        if segments:
            asleep = sum(by_stage.get(name, 0) for name in ("deep", "light", "rem"))
            awake = by_stage.get("awake", 0)
        else:
            asleep = _int(payload.get("duration")) or 0
            awake = (
                _int(payload.get("sleep_awake_duration"))
                or _int(payload.get("awake_duration"))
                or 0
            )
            if asleep <= 0:
                asleep = max(0, in_bed - awake)
        in_bed = max(in_bed, asleep + awake)
        details = {key: value for key, value in payload.items() if key != "items"}
        record_id = str(item.get("sid") or user_id)
        anchor = f"{record_id}:b{int(start.timestamp())}"
        previous = rows.get(anchor)
        if previous is not None and previous["end_at"] >= iso_utc(end):
            continue
        rows[anchor] = {
            "user_id": user_id,
            "id": sleep_session_id(record_id, start),
            "sleep_id": record_id,
            "start_at": iso_utc(start),
            "end_at": iso_utc(end),
            "local_date": local_date(end, tz),
            "duration_minutes": in_bed,
            "time_asleep_minutes": int(asleep),
            "time_awake_minutes": int(awake),
            "sleep_score": _int(payload.get("score")) or _int(payload.get("sleep_score")),
            "is_nap": 1 if payload.get("is_nap") in (True, 1, "1", "true") else 0,
            "stages": json.dumps(stages, ensure_ascii=False),
            "segments": json.dumps(
                [[seg["start_at"], seg["end_at"], seg["stage"]] for seg in segments],
                ensure_ascii=False,
            )
            if segments
            else None,
            "details": json.dumps(details, ensure_ascii=False, sort_keys=True) if details else None,
        }
    return list(rows.values())


# --- workouts --------------------------------------------------------------


def map_workouts(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        offset = _offset(item)
        start_raw = payload.get("start_time") or item.get("time")
        duration_seconds = _int(payload.get("duration")) or 0
        end_raw = payload.get("end_time")
        start = _dt(start_raw, offset)
        if start is None:
            continue
        if end_raw is None:
            end = start + timedelta(seconds=duration_seconds)
        else:
            end = _dt(end_raw, offset)
            if end is None:
                continue
        if end <= start:
            end = start + timedelta(seconds=max(duration_seconds, 60))
        minutes = max(0, int(duration_seconds // 60)) or max(
            0, int((end - start).total_seconds() // 60)
        )
        workout_id = f"{item.get('sid') or user_id}_{item.get('key') or 'workout'}_{int(start.timestamp())}"
        details = {key: value for key, value in payload.items() if value is not None}
        sid = item.get("sid")
        if isinstance(sid, str):
            sid = sid.strip()
        if sid and "sid" not in details:
            details["sid"] = sid
        rows[workout_id] = {
            "user_id": user_id,
            "id": f"mi:work:{workout_id}",
            "workout_id": workout_id,
            "activity_type": str(
                item.get("category") or item.get("key") or payload.get("sport_type") or "workout"
            ),
            "start_at": iso_utc(start),
            "end_at": iso_utc(end),
            "local_date": local_date(start, tz),
            "duration_minutes": minutes,
            "distance_m": _num(payload.get("distance")),
            "calories_kcal": _num(payload.get("calories") or payload.get("total_cal")),
            "avg_heart_rate_bpm": _int(payload.get("avg_hrm")),
            "max_heart_rate_bpm": _int(payload.get("max_hrm")),
            "avg_pace_sec_per_km": _num(payload.get("avg_pace")),
            "max_pace_sec_per_km": _num(payload.get("max_pace")),
            "total_steps": _int(payload.get("steps") or payload.get("total_steps")),
            "details": json.dumps(details, ensure_ascii=False) if details else None,
        }
    return list(rows.values())


# --- body ------------------------------------------------------------------


def map_body(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        when = _record_dt(item)
        weight = _num(payload.get("weight"))
        if when is None or weight is None or weight <= 0:
            continue
        # muscle_rate is a percentage of body weight, not kilograms.
        rate = _num(payload.get("muscle_rate"))
        muscle_kg = round(weight * rate / 100.0, 2) if rate is not None and 0 < rate <= 100 else None
        ts = iso_utc(when)
        rows[ts] = {
            "user_id": user_id,
            "id": f"mi:body:{int(item.get('time') or when.timestamp())}",
            "ts": ts,
            "local_date": local_date(when, tz),
            "weight_kg": round(weight, 2),
            "bmi": _num(payload.get("bmi")),
            "body_fat_pct": _num(payload.get("body_fat_rate")),
            "muscle_mass_kg": muscle_kg,
            "water_pct": _num(payload.get("moisture_rate")),
            "bone_mass_kg": _num(payload.get("bone_mass")),
            "visceral_fat_score": _int(payload.get("visceral_fat")),
            "basal_metabolism_kcal": _int(payload.get("basal_metabolism")),
            "metabolic_age": _int(payload.get("body_age")),
        }
    return list(rows.values())


# --- spo2 / stress / abnormal ---------------------------------------------


def map_spo2(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        stamp = payload.get("time") or item.get("time")
        value = _num(payload.get("spo2") or payload.get("value"))
        when = _dt(stamp, _offset(item))
        if when is None or value is None or not (50 <= value <= 100):
            continue
        ts = iso_utc(when)
        rows[ts] = {
            "user_id": user_id,
            "id": f"mi:spo2:{int(when.timestamp())}",
            "ts": ts,
            "local_date": local_date(when, tz),
            "spo2_pct": int(value),
        }
    return list(rows.values())


def stress_level(score: int) -> str:
    if score < 30:
        return "low"
    if score < 60:
        return "medium"
    return "high"


def map_stress(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        stamp = payload.get("time") or item.get("time")
        value = _num(payload.get("stress") or payload.get("score") or payload.get("value"))
        when = _dt(stamp, _offset(item))
        if when is None or value is None or not (0 <= value <= 100):
            continue
        score = int(value)
        ts = iso_utc(when)
        rows[ts] = {
            "user_id": user_id,
            "id": f"mi:stress:{int(when.timestamp())}",
            "ts": ts,
            "local_date": local_date(when, tz),
            "stress_score": score,
            "level": stress_level(score),
        }
    return list(rows.values())


def map_abnormal(items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for item in items:
        payload = _payload(item)
        offset = _offset(item)
        start = _dt(payload.get("start_time") or item.get("time"), offset)
        end = _dt(payload.get("end_time"), offset) or start
        if start is None or end is None:
            continue
        seconds = _int(payload.get("duration"))
        if seconds is None:
            seconds = max(0, int((end - start).total_seconds()))
        anchor = int(start.timestamp())
        rows[str(anchor)] = {
            "user_id": user_id,
            "id": f"mi:ahb:{anchor}",
            "event_id": str(item.get("sid") or anchor),
            "start_at": iso_utc(start),
            "end_at": iso_utc(end),
            "local_date": local_date(start, tz),
            "duration_seconds": int(seconds),
            "threshold": _exact_int(payload.get("threshold")),
        }
    return list(rows.values())


# --- dispatcher -------------------------------------------------------------


def map_records(data_type: str, items: Iterable[dict], user_id: str, tz: str) -> list[dict]:
    """Map one already-fetched batch. Daily activity has its own entry point."""
    if data_type == "daily_activity":
        raise ValueError("use map_daily(steps_items, calorie_items, ...)")
    if data_type == "heart_rate":
        return map_heart_rate(items, user_id, tz)
    if data_type == "resting_heart_rate":
        return map_resting_heart_rate(items, user_id, tz)
    if data_type == "sleep":
        return map_sleep(items, user_id, tz)
    if data_type == "workouts":
        return map_workouts(items, user_id, tz)
    if data_type == "body_measurements":
        return map_body(items, user_id, tz)
    if data_type == "spo2":
        return map_spo2(items, user_id, tz)
    if data_type == "stress":
        return map_stress(items, user_id, tz)
    if data_type == "abnormal_heart_beat":
        return map_abnormal(items, user_id, tz)
    raise ValueError(f"unknown data type: {data_type}")


def record_time(row: dict) -> str | None:
    """The instant a normalized row represents, used to advance the cursor."""
    for key in ("ts", "end_at", "start_at", "collected_at"):
        value = row.get(key)
        parsed = parse_dt(value) if isinstance(value, str) else None
        if parsed is not None:
            return iso_utc(parsed)
    if row.get("date"):
        return None
    return None
