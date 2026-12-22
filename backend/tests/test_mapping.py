from __future__ import annotations

import json

from mihp.xiaomi.mapping import (
    map_abnormal,
    map_activity_minutes,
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


def test_sleep_stages_segments_and_wake_day_attribution():
    # Shape and state codes mirror a real Mi Fitness record: 2=deep 3=light
    # 4=rem 5=awake, and ``duration`` counts minutes asleep (awake excluded).
    payload = {
        "bedtime": 1767308400,  # 2026-01-02 07:00 +08:00 (23:00 previous day UTC)
        "wake_up_time": 1767319200,
        "duration": 150,
        "sleep_awake_duration": 30,
        "sleep_deep_duration": 60,
        "sleep_light_duration": 60,
        "sleep_rem_duration": 30,
        "avg_hr": 58,
        "avg_hrv": 62,
        "items": [
            {"start_time": 1767312000, "end_time": 1767315600, "state": 3},
            {"start_time": 1767308400, "end_time": 1767312000, "state": 2},
            {"start_time": 1767315600, "end_time": 1767317400, "state": 4},
            {"start_time": 1767317400, "end_time": 1767319200, "state": 5},
        ],
    }
    rows = map_sleep([item(payload, 1767319200, sid="s1")], USER, TZ)
    assert len(rows) == 1
    row = rows[0]
    assert row["duration_minutes"] == 180
    assert row["time_asleep_minutes"] == 150
    assert row["time_awake_minutes"] == 30
    stages = {stage["stage"]: stage["minutes"] for stage in json.loads(row["stages"])}
    assert stages == {"deep": 60, "light": 60, "rem": 30, "awake": 30}
    segments = json.loads(row["segments"])
    assert [seg[2] for seg in segments] == ["deep", "light", "rem", "awake"]
    assert segments[0][:2] == ["2026-01-01T23:00:00+00:00", "2026-01-02T00:00:00+00:00"]
    details = json.loads(row["details"])
    assert details["avg_hrv"] == 62 and details["avg_hr"] == 58
    assert "items" not in details


def test_sleep_without_segments_uses_summary_fields():
    payload = {
        "bedtime": 1767308400,
        "wake_up_time": 1767311340,
        "duration": 49,
        "sleep_awake_duration": 0,
        "items": [],
    }
    row = map_sleep([item(payload, 1767311340)], USER, TZ)[0]
    assert row["duration_minutes"] == 49
    assert row["time_asleep_minutes"] == 49
    assert row["segments"] is None


def test_sleep_unknown_state_is_not_guessed():
    payload = {
        "bedtime": 1767308400,
        "wake_up_time": 1767312000,
        "items": [{"start_time": 1767308400, "end_time": 1767312000, "state": 9}],
    }
    row = map_sleep([item(payload, 1767312000)], USER, TZ)[0]
    assert json.loads(row["stages"]) == [{"stage": "unknown", "minutes": 60}]
    assert row["time_asleep_minutes"] == 0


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


def test_workout_details_keep_every_upstream_field():
    payload = {
        "start_time": 1767315600,
        "duration": 600,
        "vo2_max": 48,
        "hrm_aerobic_duration": 300,
        "train_load": 75,
    }
    row = map_workouts([item(payload, 1767315600, sid="w1")], USER, TZ)[0]
    details = json.loads(row["details"])
    assert details["vo2_max"] == 48
    assert details["hrm_aerobic_duration"] == 300
    assert details["train_load"] == 75
    assert details["sid"] == "w1"


def test_workout_preserves_outer_sid_without_overwriting_payload_sid():
    payload = {"start_time": 1767315600, "duration": 600, "sid": "inner_sid"}
    row = map_workouts([item(payload, 1767315600, sid="outer_sid")], USER, TZ)[0]
    assert json.loads(row["details"])["sid"] == "inner_sid"


def test_abnormal_heart_beat_duration():
    rows = map_abnormal(
        [item({"start_time": 1767315600, "end_time": 1767315900}, 1767315600)], USER, TZ
    )
    assert rows[0]["duration_seconds"] == 300


def test_sleep_snapshots_of_one_night_collapse_to_the_most_complete():
    # Upstream reports the same night several times as it progresses.
    def snapshot(wake: int) -> dict:
        return item(
            {
                "bedtime": 1767308400,
                "wake_up_time": wake,
                "items": [{"start_time": 1767308400, "end_time": wake, "state": 3}],
            },
            wake,
            sid="s1",
        )

    rows = map_sleep([snapshot(1767319200), snapshot(1767312000)], USER, TZ)
    assert len(rows) == 1
    assert rows[0]["time_asleep_minutes"] == 180


def test_activity_minutes_keep_both_series_and_leave_gaps_null():
    steps = [item({"steps": 25, "distance": 18, "calories": 2}, 1767312000)]
    calories = [item({"calories": 3}, 1767312000), item({"calories": 1}, 1767312060)]
    rows = map_activity_minutes(steps, calories, USER, TZ)
    assert [(r["steps"], r["distance_m"], r["calories_kcal"], r["step_calories_kcal"]) for r in rows] == [
        (25, 18.0, 3.0, 2.0),
        (None, None, 1.0, None),
    ]
    assert rows[0]["local_date"] == "2026-01-02"


def test_abnormal_heart_beat_keeps_threshold():
    rows = map_abnormal(
        [item({"start_time": 1767315600, "end_time": 1767315900, "threshold": 120}, 1767315600)],
        USER,
        TZ,
    )
    assert rows[0]["threshold"] == 120


def test_activity_minutes_keep_devices_apart_and_zero_is_a_value():
    steps = [
        item({"steps": 0, "distance": 0, "calories": 0}, 1767312000, sid="band"),
        item({"steps": 25}, 1767312000, sid="xiaomiwear_app"),
    ]
    rows = map_activity_minutes(steps, [], USER, TZ)
    assert [(r["device"], r["steps"]) for r in rows] == [("band", 0), ("xiaomiwear_app", 25)]


def test_heart_rate_keeps_raw_type_zero():
    rows = map_heart_rate([item({"bpm": 60, "type": 0}, 1767312000)], USER, TZ)
    assert rows[0]["raw_type"] == 0
