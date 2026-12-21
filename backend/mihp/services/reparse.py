"""Re-derive normalized tables from ``raw_records`` without touching the cloud.

Used when the mapping improves (new fields kept, a decoding bug fixed): the
untouched upstream JSON is already on disk, so history is corrected in place.
``daily_activity`` and ``heart_rate`` mix several upstream series in one raw
bucket; those are streamed in time order and split back into their series.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from ..config import Settings
from ..db import TABLES, Database
from ..timeutil import local_date
from ..xiaomi.mapping import (
    item_time,
    legacy_sleep_ids,
    map_activity_minutes,
    map_records,
)

logger = logging.getLogger(__name__)

REPARSABLE = (
    "daily_activity",
    "heart_rate",
    "sleep",
    "workouts",
    "body_measurements",
    "spo2",
    "stress",
    "abnormal_heart_beat",
)
MIXED_SERIES = ("daily_activity", "heart_rate")
BATCH = 500
STREAM_FLUSH = 20000


def reparse_from_raw(db: Database, settings: Settings, data_type: str) -> dict[str, int]:
    if data_type not in REPARSABLE:
        raise ValueError(f"{data_type} 不支持从原始数据重新解析")
    totals = {"raw": 0, "records": 0, "changed": 0}
    users = [
        row["user_id"]
        for row in db.query(
            "SELECT DISTINCT user_id FROM raw_records WHERE data_type = ?", (data_type,)
        )
    ]
    for user_id in users:
        if data_type in MIXED_SERIES:
            _reparse_mixed(db, settings, data_type, user_id, totals)
            continue
        if data_type == "sleep":
            # Snapshots of one night may sit anywhere in the table, so map the
            # whole history at once (one row per night: small), then drop the
            # per-snapshot rows the old mapping left behind.
            items = _load(db, user_id, data_type, None, 0)
            totals["raw"] += len(items)
            rows = map_records(data_type, items, user_id, settings.timezone)
            result = db.upsert(data_type, rows)
            totals["records"] += result["records"]
            totals["changed"] += result["changed"]
            stale = legacy_sleep_ids(items, user_id) - {row["id"] for row in rows}
            totals["removed"] = totals.get("removed", 0) + db.delete_ids(
                TABLES[data_type].name, user_id, stale
            )
            continue
        offset = 0
        while True:
            items = _load(db, user_id, data_type, BATCH, offset)
            if not items:
                break
            offset += BATCH
            totals["raw"] += len(items)
            result = db.upsert(data_type, map_records(data_type, items, user_id, settings.timezone))
            totals["records"] += result["records"]
            totals["changed"] += result["changed"]
    return totals


def _reparse_mixed(
    db: Database, settings: Settings, data_type: str, user_id: str, totals: dict[str, int]
) -> None:
    """Stream the bucket in upstream-time order and flush whole local days, so
    daily totals are never computed from half a day."""
    from .diagnostics import Diagnostics

    tz = settings.timezone
    buffer: list[dict] = []
    buffer_day: str | None = None

    def flush(items: list[dict]) -> None:
        if not items:
            return
        first, second = Diagnostics._split(data_type, items)
        if data_type == "daily_activity":
            # Day totals are NOT rebuilt here: before schema 4 the raw bucket
            # kept one device per minute, so totals computed at sync time (from
            # every device) are more complete than what raw can reproduce.
            rows = map_activity_minutes(first, second, user_id, tz)
            target = "activity_minutes"
        else:
            rows = map_records("heart_rate", first, user_id, tz) + map_records(
                "resting_heart_rate", second, user_id, tz
            )
            target = data_type
        result = db.upsert(target, rows)
        totals["raw"] += len(items)
        totals["records"] += result["records"]
        totals["changed"] += result["changed"]

    cursor = db.conn.execute(
        "SELECT payload, source_key FROM raw_records WHERE user_id = ? AND data_type = ? "
        "ORDER BY CAST(json_extract(payload, '$.time') AS INTEGER)",
        (user_id, data_type),
    )
    for payload, source_key in cursor:
        try:
            item = json.loads(payload)
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(item, dict):
            continue
        key = str(source_key or "")
        item["__source"] = key.split("|", 1)[0] if "|" in key else None
        when = item_time(item)
        day = local_date(when, tz) if when else buffer_day
        if day != buffer_day and len(buffer) >= STREAM_FLUSH:
            flush(buffer)
            buffer = []
        buffer_day = day
        buffer.append(item)
    flush(buffer)


def _load(db: Database, user_id: str, data_type: str, limit: int | None, offset: int) -> list[dict]:
    sql = "SELECT payload FROM raw_records WHERE user_id = ? AND data_type = ? ORDER BY source_key"
    params: list = [user_id, data_type]
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
    items = []
    for row in db.query(sql, params):
        try:
            item = json.loads(row["payload"])
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(item, dict):
            items.append(item)
    return items


def rekey_and_queue_refetch(db: Database, settings: Settings) -> dict:
    """Schema 4: device-aware raw keys, then re-fetch the history whose second
    device was overwritten in raw (multi-device minutes)."""
    moved = db.rekey_raw_with_device()
    queued = []
    for data_type in MIXED_SERIES:
        for row in db.query(
            "SELECT user_id, MIN(CAST(json_extract(payload, '$.time') AS INTEGER)) AS first "
            "FROM raw_records WHERE data_type = ? GROUP BY user_id",
            (data_type,),
        ):
            if not row["first"]:
                continue
            start = local_date(
                datetime.fromtimestamp(int(row["first"]), timezone.utc), settings.timezone
            )
            db.create_job(row["user_id"], data_type, mode="backfill", start_date=start)
            queued.append((data_type, start))
    return {"rekeyed": moved, "refetch": queued}


def apply_pending_reparse(db: Database, settings: Settings) -> None:
    """Run re-derivations queued by a schema upgrade. Idempotent, so a crash
    or a second process doing the same work is harmless."""
    pending = db.pending_reparse()
    done = []
    if "raw_device_keys" in pending:
        try:
            logger.info("原始数据按设备重新建键：%s", rekey_and_queue_refetch(db, settings))
        except Exception:  # noqa: BLE001 - keep it queued, retry next start
            logger.exception("原始数据按设备重新建键失败，下次启动重试")
            return
        done.append("raw_device_keys")
    if "workout_files" in pending:
        from .workout_files import reparse_workout_files

        try:
            logger.info("用已保存的运动明细文件重新解析：%s", reparse_workout_files(db))
            done.append("workout_files")
        except Exception:  # noqa: BLE001 - keep it queued, retry next start
            logger.exception("运动明细文件重新解析失败，下次启动重试")
    for data_type in [name for name in pending if name in REPARSABLE]:
        try:
            result = reparse_from_raw(db, settings, data_type)
        except Exception:  # noqa: BLE001 - keep it queued, retry next start
            logger.exception("从原始数据重新解析 %s 失败，下次启动重试", data_type)
            continue
        logger.info("已从原始数据重新解析 %s：%s", data_type, result)
        done.append(data_type)
    if pending:
        db.clear_pending_reparse(done)
