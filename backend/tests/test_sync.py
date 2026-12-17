from __future__ import annotations

import json

import pytest

from mihp.config import Settings
from mihp.db import Database
from mihp.services.sync import SyncEngine
from mihp.timeutil import today
from mihp.xiaomi.client import MiCloudError


def _item(value: dict, time_: int, offset: int = 28800) -> dict:
    return {"time": time_, "zone_offset": offset, "value": json.dumps(value)}


class FakeCloud:
    def __init__(self, data: dict[str, list[dict]] | None = None, failures: int = 0):
        self.data = data or {}
        self.failures = failures
        self.calls: list[tuple[str, str, str, str]] = []

    async def fetch_key(self, key: str, start: str, end: str):
        self.calls.append(("key", key, start, end))
        if self.failures > 0:
            self.failures -= 1
            raise MiCloudError("simulated cloud failure")
        return self.data.get(key, [])

    async def fetch_sport_records(self, start: str, end: str):
        self.calls.append(("sport", "sport", start, end))
        if self.failures > 0:
            self.failures -= 1
            raise MiCloudError("simulated cloud failure")
        return self.data.get("sport", [])


def make_engine(settings: Settings, db: Database, cloud: FakeCloud) -> SyncEngine:
    return SyncEngine(settings, db, None, cloud)  # type: ignore[arg-type]


def test_plan_range_uses_full_backfill_without_cursor(settings: Settings, db: Database):
    engine = make_engine(settings, db, FakeCloud())
    start, end = engine.plan_range("daily_activity", "incremental", None, None, "u1")
    assert end == today(settings.timezone)
    assert start == (__import__("datetime").date.fromisoformat(end) - __import__("datetime").timedelta(days=settings.backfill_days - 1)).isoformat()


def test_plan_range_applies_overlap_from_cursor(settings: Settings, db: Database):
    engine = make_engine(settings, db, FakeCloud())
    db.mark_sync_success("u1", "daily_activity", "2026-01-10T15:59:59+00:00")
    start, _ = engine.plan_range("daily_activity", "incremental", None, "2026-01-20", "u1")
    # daily_activity keeps a 2-day overlap -> cursor day minus one day
    assert start == "2026-01-09"

    db.mark_sync_success("u1", "heart_rate", "2026-01-10T15:59:59+00:00")
    start_hr, _ = engine.plan_range("heart_rate", "incremental", None, "2026-01-20", "u1")
    assert start_hr == "2026-01-10"


@pytest.mark.parametrize(
    ("mode", "start_date", "expected"),
    [
        ("incremental", None, "2026-01-29"),
        ("backfill", None, "2026-01-02"),
        ("full", None, "2026-01-02"),
        ("backfill", "2026-01-08", "2026-01-08"),
    ],
)
def test_manual_backfill_revisits_history_with_an_existing_cursor(
    settings, db, mode, start_date, expected,
):
    engine = make_engine(settings, db, FakeCloud())
    db.mark_sync_success("u1", "heart_rate", "2026-01-29T08:00:00+00:00")
    assert engine.plan_range("heart_rate", mode, start_date, "2026-01-31", "u1") == (
        expected, "2026-01-31",
    )


def test_chunks_respect_chunk_days(settings: Settings, db: Database):
    engine = make_engine(settings, db, FakeCloud())
    ranges = engine.chunk_ranges("2026-01-01", "2026-01-15")
    assert ranges == [
        ("2026-01-01", "2026-01-07"),
        ("2026-01-08", "2026-01-14"),
        ("2026-01-15", "2026-01-15"),
    ]


@pytest.mark.asyncio
async def test_incremental_sync_is_idempotent(settings: Settings, db: Database):
    cloud = FakeCloud(
        {
            "steps": [
                _item({"steps": 500, "distance": 400, "calories": 30}, 1767315600),
            ]
        }
    )
    engine = make_engine(settings, db, cloud)
    job_id = db.create_job("u1", "daily_activity")
    job = db.claim_job()
    assert job is not None and job["id"] == job_id

    result = await engine.run_job(job)
    assert result["status"] == "ok"
    assert result["records"] >= 1
    assert db.scalar("SELECT COUNT(*) FROM daily_activity") == 1
    assert db.scalar("SELECT steps FROM daily_activity") == 500

    # A second pass over the same data must not duplicate or rewrite rows.
    second = db.create_job("u1", "daily_activity")
    job2 = db.claim_job()
    assert job2 is not None and job2["id"] == second
    result2 = await engine.run_job(job2)
    assert result2["status"] == "ok"
    assert result2["changed"] == 0
    assert db.scalar("SELECT COUNT(*) FROM daily_activity") == 1


@pytest.mark.asyncio
async def test_cursor_advances_after_success_only(settings: Settings, db: Database):
    cloud = FakeCloud({"steps": [_item({"steps": 10}, 1767315600)]})
    engine = make_engine(settings, db, cloud)
    job = {"id": db.create_job("u1", "daily_activity"), "user_id": "u1", "data_type": "daily_activity",
           "mode": "backfill", "start_date": "2026-01-02", "end_date": "2026-01-02"}
    await engine.run_job(job)
    state = db.get_sync_state("u1", "daily_activity")
    assert state["cursor_at"].startswith("2026-01-02")
    assert state["consecutive_failures"] == 0


@pytest.mark.asyncio
async def test_failed_chunk_resumes_without_skipping_data(settings: Settings, db: Database):
    cloud = FakeCloud({"steps": [_item({"steps": 42}, 1767315600)]}, failures=50)
    engine = make_engine(settings, db, cloud)
    job = {"id": db.create_job("u1", "daily_activity", mode="backfill", start_date="2026-01-02",
                               end_date="2026-01-09"),
           "user_id": "u1", "data_type": "daily_activity", "mode": "backfill",
           "start_date": "2026-01-02", "end_date": "2026-01-09"}

    first = await engine.run_job(job)
    assert first["status"] == "error"
    assert db.scalar("SELECT COUNT(*) FROM daily_activity") == 0
    state = db.get_sync_state("u1", "daily_activity")
    assert state["consecutive_failures"] == 1
    assert state["cursor_at"] is None

    # Operator retries: the failed chunk goes back to pending and nothing is skipped.
    cloud.failures = 0
    db.reset_chunk(job["id"], 0)
    db.reset_chunk(job["id"], 1)
    db.requeue_job(job["id"])
    claimed = db.claim_job()
    assert claimed is not None
    second = await engine.run_job(claimed)
    assert second["status"] == "ok"
    assert db.scalar("SELECT COUNT(*) FROM daily_activity") == 1


@pytest.mark.asyncio
async def test_heart_rate_sync_merges_resting_samples(settings: Settings, db: Database):
    cloud = FakeCloud(
        {
            "heart_rate": [_item({"bpm": 71, "type": 0}, 1767315600)],
            "resting_heart_rate": [_item({"bpm": 52, "date_time": 1767315600}, 1767315600)],
        }
    )
    engine = make_engine(settings, db, cloud)
    job = {"id": db.create_job("u1", "heart_rate", mode="backfill", start_date="2026-01-02",
                               end_date="2026-01-02"),
           "user_id": "u1", "data_type": "heart_rate", "mode": "backfill",
           "start_date": "2026-01-02", "end_date": "2026-01-02"}
    result = await engine.run_job(job)
    assert result["status"] == "ok"
    types = {row["sample_type"] for row in db.query("SELECT sample_type FROM heart_rate_samples")}
    assert types == {"passive", "resting"}


@pytest.mark.asyncio
async def test_raw_payload_is_retained(settings: Settings, db: Database):
    cloud = FakeCloud({"steps": [_item({"steps": 7}, 1767315600)]})
    engine = make_engine(settings, db, cloud)
    job = {"id": db.create_job("u1", "daily_activity", mode="backfill", start_date="2026-01-02",
                               end_date="2026-01-02"),
           "user_id": "u1", "data_type": "daily_activity", "mode": "backfill",
           "start_date": "2026-01-02", "end_date": "2026-01-02"}
    await engine.run_job(job)
    raw = db.query_one("SELECT payload FROM raw_records")
    assert raw is not None
    assert json.loads(raw["payload"])["value"] == json.dumps({"steps": 7})
