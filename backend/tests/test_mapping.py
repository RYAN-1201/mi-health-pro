from __future__ import annotations

import json

from mihp.xiaomi.mapping import (
    map_abnormal,
    map_body,
    map_daily,
    map_heart_rate,
    map_resting_heart_rate,
    map_sleep,
    map_spo2,
    map_stress,
    map_workouts,
)

TZ = "Asia/Shanghai"
USER = "u1"


def item(value: dict, time_: int, offset: int = 28800, **extra) -> dict:
    return {
        "time": time_,
        "zone_offset": offset,
        "zone_name": "Asia/Shanghai",
        "value": json.dumps(value),
        **extra,
    }


def test_daily_activity_sums_minute_slices_into_one_day():
    # 2026-01-02T09:00+08:00 and 18:00+08:00 are the same local day.
    items = [
        item({"steps": 100, "distance": 80, "calories": 10}, 1767315600),
        item({"steps": 250, "distance": 190, "calories": 25}, 1767348000),
    ]
    rows = map_daily(items, [], USER, TZ)
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-01-02"
    assert rows[0]["steps"] == 350
    assert rows[0]["distance_m"] == 270.0
    assert rows[0]["active_kcal"] == 35.0


def test_daily_activity_prefers_dedicated_calorie_series():
    steps = [item({"steps": 100, "distance": 80, "calories": 10}, 1767315600)]
    calories = [
        item({"calories": 40}, 1767315600),
        item({"calories": 60}, 1767348000),
    ]
    rows = map_daily(steps, calories, USER, TZ)
    assert rows[0]["active_kcal"] == 100.0


def test_parallel_devices_use_one_step_sample_per_minute():
    minute = 1767315600
    steps = [
        item({"steps": 100, "distance": 73, "calories": 6}, minute, sid="band"),
        item({"steps": 90, "distance": 80, "calories": 9}, minute + 31, sid="phone"),
        item({"steps": 20, "distance": 14, "calories": 1}, minute + 60, sid="phone"),
    ]
    for samples in (steps, reversed(steps)):
        (row,) = map_daily(samples, [], USER, TZ)
        assert (row["steps"], row["distance_m"], row["active_kcal"]) == (120, 87, 7)


def test_parallel_calorie_series_uses_its_own_minute_maximum():
    minute = 1767315600
    steps = [item({"steps": 100, "calories": 6}, minute, sid="band")]
    calories = [
        item({"calories": 4}, minute, sid="band"),
        item({"calories": 5}, minute + 20, sid="phone"),
        item({"calories": 2}, minute + 60, sid="band"),
    ]
    (row,) = map_daily(steps, calories, USER, TZ)
    assert row["active_kcal"] == 7


def test_equal_step_counts_keep_the_latest_update_regardless_of_order():
    stamp = 1767315600
    band = item({"steps": 100, "distance": 73}, stamp, sid="band", update_time=stamp + 30)
    phone = item({"steps": 100, "distance": 64}, stamp, sid="phone", update_time=stamp + 10)
    for samples in ([band, phone], [phone, band]):
        (row,) = map_daily(samples, [], USER, TZ)
        assert (row["steps"], row["distance_m"]) == (100, 73)


def test_daily_activity_never_invents_a_zero_day():
    rows = map_daily([], [], USER, TZ)
    assert rows == []


def test_heart_rate_filters_impossible_values_and_marks_type():
    items = [
        item({"bpm": 72, "type": 0}, 1767315600),
        item({"bpm": 999, "type": 1}, 1767315660),
        item({"bpm": 0, "type": 1}, 1767315720),
        item({"bpm": 120, "type": 1}, 1767315780),
    ]
    rows = map_heart_rate(items, USER, TZ)
    assert {row["bpm"] for row in rows} == {72, 120}
    assert {row["sample_type"] for row in rows} == {"passive", "active"}


def test_resting_heart_rate_uses_measurement_timestamp():
    rows = map_resting_heart_rate(
        [item({"bpm": 54, "date_time": 1767315600}, 1767400000)], USER, TZ
    )
    assert rows[0]["sample_type"] == "resting"
    assert rows[0]["ts"].startswith("2026-01-02")


def test_sleep_stages_and_wake_day_attribution():
    payload = {
        "bedtime": 1767308400,  # 2026-01-02 07:00 +08:00 (23:00 previous day UTC)
        "wake_up_time": 1767333600,
        "duration": 420,
        "awake_duration": 30,
        "score": 88,
        "items": [
            {"start_time": 1767308400, "end_time": 1767312000, "state": 1},
            {"start_time": 1767312000, "end_time": 1767315600, "state": 2},
            {"start_time": 1767315600, "end_time": 1767317400, "state": 5},
            {"start_time": 1767317400, "end_time": 1767319200, "state": 4},
        ],
    }
    rows = map_sleep([item(payload, 1767333600, sid="s1")], USER, TZ)
    assert len(rows) == 1
    row = rows[0]
    assert row["time_asleep_minutes"] == 390
    assert row["time_awake_minutes"] == 30
    assert row["sleep_score"] == 88
    stages = {stage["stage"]: stage["minutes"] for stage in json.loads(row["stages"])}
    assert stages == {"deep": 60, "light": 60, "rem": 30, "awake": 30}


def test_sleep_skips_records_without_a_valid_range():
    rows = map_sleep([item({"duration": 100}, 1767333600)], USER, TZ)
    assert rows == []


def test_body_skips_zero_weight_and_converts_muscle_rate():
    items = [
        item({"weight": 0, "bmi": 0}, 1767315600),
        item({"weight": 70, "bmi": 22.5, "body_fat_rate": 18.2, "muscle_rate": 40}, 1767402000),
    ]
    rows = map_body(items, USER, TZ)
    assert len(rows) == 1
    assert rows[0]["weight_kg"] == 70.0
    assert rows[0]["muscle_mass_kg"] == 28.0
    assert rows[0]["body_fat_pct"] == 18.2


def test_spo2_and_stress_reject_out_of_range_values():
    spo2 = map_spo2([item({"spo2": 97}, 1767315600), item({"spo2": 10}, 1767315660)], USER, TZ)
    assert [row["spo2_pct"] for row in spo2] == [97]
    stress = map_stress(
        [item({"stress": 20}, 1767315600), item({"stress": 75}, 1767315660)], USER, TZ
    )
    assert [row["level"] for row in stress] == ["low", "high"]


def test_workout_duration_and_type():
    payload = {
        "start_time": 1767315600,
        "end_time": 1767319200,
        "duration": 3600,
        "distance": 5200,
        "calories": 320,
        "avg_hrm": 140,
    }
    rows = map_workouts([item(payload, 1767315600, sid="w1", key="running")], USER, TZ)
    assert rows[0]["duration_minutes"] == 60
    assert rows[0]["distance_m"] == 5200.0
    assert rows[0]["activity_type"] in ("running", "workout")


def test_abnormal_heart_beat_duration():
    rows = map_abnormal(
        [item({"start_time": 1767315600, "end_time": 1767315900}, 1767315600)], USER, TZ
    )
    assert rows[0]["duration_seconds"] == 300
