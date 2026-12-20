from __future__ import annotations

import json

from mihp.config import Settings
from mihp.db import Database
from mihp.services.diagnostics import Diagnostics


def _raw(item: dict) -> str:
    return json.dumps(item)


def test_daily_activity_raw_bucket_is_split_back_into_series(settings: Settings, db: Database):
    steps = {
        "time": 1767315600,
        "zone_offset": 28800,
        "value": json.dumps({"steps": 300, "distance": 250, "calories": 20}),
    }
    calories = {
        "time": 1767315000,
        "zone_offset": 28800,
        "value": json.dumps({"calories": 80}),
    }
    db.save_raw("u1", "daily_activity", [steps, calories])

    service = Diagnostics(db, settings)
    overview = service.overview("u1")
    entry = next(item for item in overview["types"] if item["data_type"] == "daily_activity")
    assert entry["raw"] == 2
    assert entry["parsed"] == 1

    result = service.reparse("daily_activity", "u1")
    assert result["parsed"] == 1
    row = db.query_one("SELECT steps, active_kcal FROM daily_activity")
    assert row["steps"] == 300
    # The dedicated calories series wins over the steps payload's calories field.
    assert row["active_kcal"] == 80.0


def test_heart_rate_raw_bucket_separates_resting_samples(settings: Settings, db: Database):
    normal = {"time": 1767315600, "zone_offset": 28800, "value": json.dumps({"bpm": 72, "type": 0})}
    resting = {
        "time": 1767315600,
        "zone_offset": 28800,
        "value": json.dumps({"bpm": 54, "date_time": 1767315600}),
    }
    # Same timestamp, two series: the series is part of the raw key, so neither
    # record overwrites the other.
    db.save_raw("u1", "heart_rate", [normal], source="heart_rate")
    db.save_raw("u1", "heart_rate", [resting], source="resting_heart_rate")
    assert db.scalar("SELECT COUNT(*) FROM raw_records") == 2

    service = Diagnostics(db, settings)
    service.reparse("heart_rate", "u1")
    types = {
        row["sample_type"]
        for row in db.query("SELECT sample_type FROM heart_rate_samples")
    }
    assert types == {"passive", "resting"}


def test_legacy_raw_rows_without_series_are_still_split(settings: Settings, db: Database):
    """Rows written before the series was part of the key still re-parse."""
    legacy = [
        {"time": 1767315600, "value": json.dumps({"bpm": 70, "type": 0})},
        {"time": 1767315660, "value": json.dumps({"bpm": 52, "date_time": 1767315660})},
    ]
    db.save_raw("u1", "heart_rate", legacy)

    Diagnostics(db, settings).reparse("heart_rate", "u1")
    types = {
        row["sample_type"]
        for row in db.query("SELECT sample_type FROM heart_rate_samples")
    }
    assert types == {"passive", "resting"}


def test_reparse_keeps_both_devices_at_the_same_second(settings, db):
    stamp = 1767315600
    steps = [
        {"sid": "band", "time": stamp, "value": {"steps": 100, "distance": 73}},
        {"sid": "phone", "time": stamp, "value": {"steps": 90, "distance": 65}},
    ]
    calories = [
        {"sid": "band", "time": stamp, "value": {"calories": 4}},
        {"sid": "phone", "time": stamp, "value": {"calories": 5}},
    ]
    for _ in range(2):
        db.save_raw("u1", "daily_activity", steps, source="steps")
        db.save_raw("u1", "daily_activity", calories, source="calories")
    assert db.scalar("SELECT COUNT(*) FROM raw_records") == 4
    service = Diagnostics(db, settings)
    service.reparse("daily_activity", "u1")
    row = db.query_one("SELECT steps, distance_m, active_kcal FROM daily_activity")
    assert row == {"steps": 100, "distance_m": 73, "active_kcal": 5}
    assert service.reparse("daily_activity", "u1")["unchanged"] == 1


def test_reparse_prefers_refetched_device_sample_over_legacy_key(settings, db):
    stamp = 1767315600
    old = {"sid": "band", "time": stamp, "value": {"steps": 150}}
    db.save_raw("u1", "daily_activity", [old], source="steps")
    db.conn.execute("UPDATE raw_records SET source_key = ?", (f"steps|{stamp}",))
    updated = {**old, "value": {"steps": 95}}
    db.save_raw("u1", "daily_activity", [updated], source="steps")
    Diagnostics(db, settings).reparse("daily_activity", "u1")
    assert db.scalar("SELECT steps FROM daily_activity") == 95


def test_reparse_is_idempotent(settings: Settings, db: Database):
    item = {
        "time": 1767315600,
        "zone_offset": 28800,
        "value": json.dumps({"spo2": 97}),
    }
    db.save_raw("u1", "spo2", [item])
    service = Diagnostics(db, settings)

    first = service.reparse("spo2", "u1")
    assert first["parsed"] == 1
    second = service.reparse("spo2", "u1")
    assert second["unchanged"] == 1
    assert db.scalar("SELECT COUNT(*) FROM spo2_samples") == 1


def test_overview_flags_raw_without_rows(settings: Settings, db: Database):
    db.save_raw(
        "u1",
        "sleep",
        [{"time": 1767315600, "zone_offset": 28800, "value": json.dumps({"unexpected": True})}],
    )
    overview = Diagnostics(db, settings).overview("u1")
    entry = next(item for item in overview["types"] if item["data_type"] == "sleep")
    assert entry["raw"] == 1
    assert entry["stored"] == 0
    assert entry["diagnosis"] is not None
    assert overview["warnings"]


def test_overview_reports_absent_data_distinctly(settings: Settings, db: Database):
    overview = Diagnostics(db, settings).overview("u1")
    entry = next(item for item in overview["types"] if item["data_type"] == "body_measurements")
    assert entry["raw"] == 0
    assert entry["stored"] == 0
    assert "上游未返回" in entry["diagnosis"]


def test_field_coverage_counts_payload_keys(settings: Settings, db: Database):
    items = [
        {"time": 1767315600 + index, "value": json.dumps({"bpm": 70, "type": 0})}
        for index in range(4)
    ]
    db.save_raw("u1", "heart_rate", items)
    overview = Diagnostics(db, settings).overview("u1")
    entry = next(item for item in overview["types"] if item["data_type"] == "heart_rate")
    fields = {field["name"]: field for field in entry["fields"]}
    assert fields["bpm"]["ratio"] == 1.0
