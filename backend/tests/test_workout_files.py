"""Workout detail files: fetch, keep bytes, parse exactly, query."""

from __future__ import annotations

import asyncio
import json
import struct

from mihp.services.query import QueryService
from mihp.services.workout_files import fetch_missing, reparse_workout_files
from mihp.xiaomi import fds

START = 1_794_838_080


def le(value: int) -> bytes:
    return struct.pack("<I", value)


def strength_record(bpm: list[int]) -> bytes:
    """Proto 8 v3 file: hr, kcal tick, two more 1-byte dims per second."""
    seg = le(len(bpm)) + le(START) + b"\x7f" + b"".join(bytes([v, 1, 0, 0]) for v in bpm)
    return le(START) + bytes([32, 3, 8, 0]) + b"\xff\xbb" + seg


class FakeClient:
    def __init__(self, files: dict[int, object]):
        self.files = files
        self.calls: list[tuple] = []

    async def fetch_sport_file(self, sid, time_sec, tz, proto, file_type):
        self.calls.append((sid, time_sec, tz, proto, file_type))
        value = self.files.get(file_type)
        if isinstance(value, Exception):
            raise value
        return value


def add_workout(db, workout_id="mi:work:w1"):
    details = {"did": "band", "start_time": START, "timezone": 32, "proto_type": 8, "avg_hrm": 100}
    db.upsert(
        "workouts",
        [
            {
                "user_id": "u1",
                "id": workout_id,
                "workout_id": "w1",
                "activity_type": "strength",
                "start_at": "2026-11-18T03:28:00+00:00",
                "end_at": "2026-11-18T03:29:00+00:00",
                "local_date": "2026-11-18",
                "duration_minutes": 1,
                "details": json.dumps(details),
            }
        ],
    )


def test_fetch_missing_stores_bytes_samples_and_states(db):
    add_workout(db)
    client = FakeClient({0: strength_record([0, 98, 101, 103]), 2: None, 3: RuntimeError("boom")})
    stats = asyncio.run(fetch_missing(db, client, "u1"))
    assert stats == {"workouts": 1, "files": 1, "missing": 1, "errors": 1}
    assert client.calls[0] == ("band", START, 32, 8, 0)

    states = db.workout_file_states("u1", "mi:work:w1")
    assert states[0]["status"] == "ok" and states[0]["parsed"] == 1 and states[0]["proto"] == 8
    assert states[2]["status"] == "missing"
    assert states[3]["status"] == "error"

    samples = db.query("SELECT heart_rate, calorie_tick, fields FROM workout_samples ORDER BY ts")
    assert [s["heart_rate"] for s in samples] == [None, 98, 101, 103]  # 0 = no reading
    # Dims 38/39 are stored but flagged invalid (nibble B): not reported as values.
    assert json.loads(samples[1]["fields"]) == {"2": 1, "5": 98}

    # Next run: only the errored file is retried, the missing one is not.
    client2 = FakeClient({3: None})
    asyncio.run(fetch_missing(db, client2, "u1"))
    assert [c[4] for c in client2.calls] == [3]


def test_reparse_rebuilds_from_stored_bytes(db):
    add_workout(db)
    asyncio.run(fetch_missing(db, FakeClient({0: strength_record([90, 91]), 2: None, 3: None}), "u1"))
    db.conn.execute("DELETE FROM workout_samples")
    db.conn.commit()
    assert reparse_workout_files(db) == {"files": 1, "parsed": 1}
    assert db.query_one("SELECT COUNT(*) AS n FROM workout_samples")["n"] == 2


def test_unknown_layout_is_kept_but_not_parsed(db):
    add_workout(db)
    odd = le(START) + bytes([32, 1, 26, 0]) + b"\x01\x02\x03"
    asyncio.run(fetch_missing(db, FakeClient({0: odd, 2: None, 3: None}), "u1"))
    state = db.workout_file_states("u1", "mi:work:w1")[0]
    assert state["status"] == "ok" and state["parsed"] == 0 and state["size"] == len(odd)
    assert db.query_one("SELECT COUNT(*) AS n FROM workout_samples")["n"] == 0


def test_detail_query_thins_without_averaging(db, settings, auth, monkeypatch):
    add_workout(db)
    asyncio.run(
        fetch_missing(db, FakeClient({0: strength_record([100, 120, 140, 160]), 2: None, 3: None}), "u1")
    )
    query = QueryService(db, settings, auth)
    monkeypatch.setattr(query, "_user_id", lambda: "u1")
    full = query.workout_detail("mi:work:w1")["data"]
    assert full["summary"]["heart_rate_max"] == 160 and full["summary"]["samples"] == 4
    thinned = query.workout_detail("w1", every=2)["data"]
    assert [s["heart_rate"] for s in thinned["samples"]] == [100, 140]
    assert {f["file_type"]: f["status"] for f in thinned["files"]} == {
        "record": "ok", "gps": "missing", "recovery": "missing",
    }
    assert fds.DIM_HEART_RATE == 5
