from __future__ import annotations

import pytest

from mihp.db import Database


def _activity(day: str, steps: int, user: str = "u1") -> dict:
    return {
        "user_id": user,
        "id": f"mi:act:{day}",
        "date": day,
        "steps": steps,
        "distance_m": 0.0,
        "active_kcal": 0.0,
        "total_kcal": None,
        "floors": None,
        "active_minutes": None,
        "timezone": "Asia/Shanghai",
        "collected_at": None,
    }


def test_upsert_is_idempotent(db: Database):
    first = db.upsert("daily_activity", [_activity("2026-01-02", 1000)])
    assert first == {"records": 1, "changed": 1, "unchanged": 0}

    second = db.upsert("daily_activity", [_activity("2026-01-02", 1000)])
    assert second["records"] == 1
    assert second["changed"] == 0
    assert second["unchanged"] == 1

    rows = db.query("SELECT COUNT(*) AS c FROM daily_activity")
    assert rows[0]["c"] == 1


def test_upsert_updates_changed_values_only(db: Database):
    db.upsert("daily_activity", [_activity("2026-01-02", 1000)])
    before = db.query_one("SELECT updated_at, created_at FROM daily_activity")
    db.upsert("daily_activity", [_activity("2026-01-02", 1200)])
    row = db.query_one("SELECT steps, updated_at, created_at FROM daily_activity")
    assert row["steps"] == 1200
    # Unchanged rows must not be rewritten; changed values are.
    assert before is not None
    assert row["created_at"] == before["created_at"]


def test_sync_cursor_never_regresses(db: Database):
    db.mark_sync_success("u1", "heart_rate", "2026-01-05T00:00:00+00:00")
    db.mark_sync_success("u1", "heart_rate", "2026-01-03T00:00:00+00:00")
    state = db.get_sync_state("u1", "heart_rate")
    assert state["cursor_at"] == "2026-01-05T00:00:00+00:00"
    assert state["consecutive_failures"] == 0


def test_failure_counter_then_reset(db: Database):
    db.mark_sync_failure("u1", "sleep", "boom")
    db.mark_sync_failure("u1", "sleep", "boom again")
    assert db.get_sync_state("u1", "sleep")["consecutive_failures"] == 2
    db.mark_sync_success("u1", "sleep", None)
    state = db.get_sync_state("u1", "sleep")
    assert state["consecutive_failures"] == 0
    assert state["last_error"] is None


def test_create_job_deduplicates_pending_work(db: Database):
    first = db.create_job("u1", "sleep", mode="incremental")
    second = db.create_job("u1", "sleep", mode="incremental")
    assert first == second
    assert len(db.list_jobs()) == 1


def test_claim_and_recover_interrupted_jobs(db: Database):
    job_id = db.create_job("u1", "sleep", mode="incremental")
    claimed = db.claim_job()
    assert claimed is not None and claimed["id"] == job_id
    assert claimed["status"] == "running"
    assert db.claim_job() is None

    assert db.recover_interrupted_jobs() == 1
    again = db.claim_job()
    assert again is not None and again["id"] == job_id
    assert again["attempts"] == 2


def test_chunk_progress_survives_recovery(db: Database):
    job_id = db.create_job("u1", "sleep")
    db.claim_job()
    db.ensure_chunks(job_id, [("2026-01-01", "2026-01-07"), ("2026-01-08", "2026-01-14")])
    db.mark_chunk(job_id, 0, "done", 12)
    db.mark_chunk(job_id, 1, "running")

    db.recover_interrupted_jobs()
    pending = db.pending_chunks(job_id)
    assert [chunk["seq"] for chunk in pending] == [1]
    assert pending[0]["status"] == "pending"


def test_api_keys_store_only_hash(db: Database):
    from mihp.security import hash_api_key

    db.add_api_key("claude", "mihp_abcd", hash_api_key("mihp_secret"), "read,sync")
    assert db.find_api_key(hash_api_key("mihp_secret")) is not None
    assert db.find_api_key("mihp_secret") is None
    stored = db.list_api_keys()[0]
    assert "digest" not in stored
    assert stored["prefix"] == "mihp_abcd"


def test_credentials_roundtrip(db: Database):
    db.save_credentials("u1", "cn", "ciphertext")
    row = db.load_credentials()
    assert row["user_id"] == "u1"
    assert row["secret"] == "ciphertext"
    db.save_credentials("u1", "cn", "rotated")
    assert db.load_credentials()["secret"] == "rotated"
    db.clear_credentials()
    assert db.load_credentials() is None


@pytest.mark.parametrize("rows", [0, 1, 50])
def test_raw_records_are_deduplicated(db: Database, rows: int):
    items = [{"time": 1000 + i, "value": "{}"} for i in range(rows)]
    db.save_raw("u1", "steps", items)
    db.save_raw("u1", "steps", items)
    count = db.scalar("SELECT COUNT(*) FROM raw_records")
    assert count == rows


def test_upgrade_adds_columns_and_reparses_sleep_from_raw(settings):
    import json
    import sqlite3

    from mihp.services.reparse import apply_pending_reparse

    # A v2 database: sleep table without segments/details, wrong stage data.
    conn = sqlite3.connect(settings.db_path)
    conn.executescript(
        """
        CREATE TABLE schema_meta (version INTEGER NOT NULL);
        INSERT INTO schema_meta VALUES (2);
        CREATE TABLE sleep_sessions (
            user_id TEXT NOT NULL, id TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'mi_fitness',
            sleep_id TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL,
            local_date TEXT NOT NULL, duration_minutes INTEGER NOT NULL,
            time_asleep_minutes INTEGER NOT NULL, time_awake_minutes INTEGER NOT NULL,
            sleep_score INTEGER, is_nap INTEGER NOT NULL DEFAULT 0, stages TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, id)
        );
        """
    )
    raw = {
        "sid": "s1",
        "key": "sleep",
        "time": 1767319200,
        "zone_offset": 28800,
        "value": json.dumps(
            {
                "bedtime": 1767312000,
                "wake_up_time": 1767319200,
                "duration": 90,
                "items": [
                    {"start_time": 1767312000, "end_time": 1767315600, "state": 2},
                    {"start_time": 1767315600, "end_time": 1767317400, "state": 4},
                    {"start_time": 1767317400, "end_time": 1767319200, "state": 5},
                ],
            }
        ),
    }
    conn.execute(
        "INSERT INTO sleep_sessions VALUES ('u1','mi:sleep:s1:1767319200','mi_fitness','s1',"
        "'2026-01-02T00:00:00Z','2026-01-02T02:00:00Z','2026-01-02',90,60,30,NULL,0,"
        "'[{\"stage\":\"light\",\"minutes\":60}]','x','x')"
    )
    conn.commit()
    conn.close()

    db = Database(settings.db_path)
    db.init()
    db.save_raw("u1", "sleep", [raw], source="sleep")
    assert db.pending_reparse() == ["sleep", "workouts"]
    apply_pending_reparse(db, settings)
    assert db.pending_reparse() == []

    row = db.query_one("SELECT * FROM sleep_sessions")
    assert row["duration_minutes"] == 120
    assert row["time_asleep_minutes"] == 90
    assert row["time_awake_minutes"] == 30
    stages = {s["stage"]: s["minutes"] for s in json.loads(row["stages"])}
    assert stages == {"deep": 60, "rem": 30, "awake": 30}
    assert len(json.loads(row["segments"])) == 3

    # A second start does nothing more.
    db.init()
    assert db.pending_reparse() == []
