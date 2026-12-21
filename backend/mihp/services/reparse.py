"""Re-derive normalized tables from ``raw_records`` without touching the cloud.

Used when the mapping improves (new fields kept, a decoding bug fixed): the
untouched upstream JSON is already on disk, so history is corrected in place.
Only types whose raw bucket holds a single upstream series are supported;
``daily_activity`` and ``heart_rate`` mix series and are re-synced instead.
"""

from __future__ import annotations

import json
import logging

from ..config import Settings
from ..db import TABLES, Database
from ..xiaomi.mapping import legacy_sleep_ids, map_records

logger = logging.getLogger(__name__)

REPARSABLE = ("sleep", "workouts", "body_measurements", "spo2", "stress", "abnormal_heart_beat")
BATCH = 500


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


def apply_pending_reparse(db: Database, settings: Settings) -> None:
    """Run re-derivations queued by a schema upgrade. Idempotent, so a crash
    or a second process doing the same work is harmless."""
    pending = [name for name in db.pending_reparse() if name in REPARSABLE]
    done = []
    for data_type in pending:
        try:
            result = reparse_from_raw(db, settings, data_type)
        except Exception:  # noqa: BLE001 - keep it queued, retry next start
            logger.exception("从原始数据重新解析 %s 失败，下次启动重试", data_type)
            continue
        logger.info("已从原始数据重新解析 %s：%s", data_type, result)
        done.append(data_type)
    if pending:
        db.clear_pending_reparse(done)
