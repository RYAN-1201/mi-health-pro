"""SQLite storage: schema, idempotent upserts, sync bookkeeping.

Design notes
------------
* WAL mode + a single writer. The API only reads; the worker only writes, so the
  two never contend beyond SQLite's normal read/write concurrency.
* Every business table is keyed by ``(user_id, id)`` where ``id`` is derived
  deterministically from the upstream natural key. Re-running a sync therefore
  upserts rather than duplicating.
* ``ON CONFLICT ... WHERE (...) IS NOT (excluded...)`` means unchanged rows are
  not rewritten and ``updated_at`` is not touched, so a row's mtime is honest.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .timeutil import iso_utc, utcnow

SCHEMA_VERSION = 6

# Schema upgrades whose mapping changed: re-derive these tables from raw_records.
REPARSE_ON_UPGRADE = {
    3: ("sleep", "workouts"),
    4: ("raw_device_keys", "daily_activity", "heart_rate", "abnormal_heart_beat"),
    6: ("workout_files",),
}
REPARSE_PENDING_KEY = "reparse_pending"

_COMMON = (
    ("user_id", "TEXT NOT NULL"),
    ("id", "TEXT NOT NULL"),
    ("source", "TEXT NOT NULL DEFAULT 'mi_fitness'"),
)


@dataclass(frozen=True)
class TableSpec:
    """Declarative table shape; drives DDL, upsert SQL and the query layer."""

    name: str
    columns: tuple[tuple[str, str], ...]
    date_column: str
    time_column: str
    extra_indexes: tuple[tuple[str, str], ...] = ()

    @property
    def insert_columns(self) -> tuple[str, ...]:
        return ("user_id", "id", *(name for name, _ in self.columns), "created_at", "updated_at")

    @property
    def business_columns(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.columns)

    @property
    def upsert_sql(self) -> str:
        cols = self.insert_columns
        placeholders = ", ".join("?" for _ in cols)
        updates = [c for c in cols if c not in ("user_id", "id", "created_at")]
        assignments = ", ".join(f"{c} = excluded.{c}" for c in updates)
        compare_left = ", ".join(self.business_columns)
        compare_right = ", ".join(f"excluded.{c}" for c in self.business_columns)
        return (
            f"INSERT INTO {self.name} ({', '.join(cols)}) VALUES ({placeholders}) "
            f"ON CONFLICT(user_id, id) DO UPDATE SET {assignments} "
            f"WHERE ({compare_left}) IS NOT ({compare_right})"
        )

    def ddl(self) -> str:
        body = ", ".join(f"{name} {sql_type}" for name, sql_type in _COMMON)
        body += ", " + ", ".join(f"{name} {sql_type}" for name, sql_type in self.columns)
        body += ", created_at TEXT NOT NULL, updated_at TEXT NOT NULL"
        body += ", PRIMARY KEY (user_id, id)"
        return f"CREATE TABLE IF NOT EXISTS {self.name} ({body})"

    def index_ddls(self) -> list[str]:
        out = [
            f"CREATE INDEX IF NOT EXISTS idx_{self.name}_date "
            f"ON {self.name}(user_id, {self.date_column})",
            f"CREATE INDEX IF NOT EXISTS idx_{self.name}_time "
            f"ON {self.name}(user_id, {self.time_column})",
        ]
        for suffix, cols in self.extra_indexes:
            out.append(
                f"CREATE INDEX IF NOT EXISTS idx_{self.name}_{suffix} ON {self.name}({cols})"
            )
        return out


TABLES: dict[str, TableSpec] = {
    "daily_activity": TableSpec(
        name="daily_activity",
        columns=(
            ("date", "TEXT NOT NULL"),
            ("steps", "INTEGER NOT NULL DEFAULT 0"),
            ("distance_m", "REAL NOT NULL DEFAULT 0"),
            ("active_kcal", "REAL NOT NULL DEFAULT 0"),
            ("total_kcal", "REAL"),
            ("floors", "INTEGER"),
            ("active_minutes", "INTEGER"),
            ("timezone", "TEXT"),
            ("collected_at", "TEXT"),
        ),
        date_column="date",
        time_column="date",
    ),
    "heart_rate": TableSpec(
        name="heart_rate_samples",
        columns=(
            ("ts", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("bpm", "INTEGER NOT NULL"),
            ("sample_type", "TEXT NOT NULL DEFAULT 'passive'"),
            ("raw_type", "INTEGER"),
        ),
        date_column="local_date",
        time_column="ts",
        extra_indexes=(("type_ts", "user_id, sample_type, ts"),),
    ),
    "sleep": TableSpec(
        name="sleep_sessions",
        columns=(
            ("sleep_id", "TEXT NOT NULL"),
            ("start_at", "TEXT NOT NULL"),
            ("end_at", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("duration_minutes", "INTEGER NOT NULL"),
            ("time_asleep_minutes", "INTEGER NOT NULL"),
            ("time_awake_minutes", "INTEGER NOT NULL"),
            ("sleep_score", "INTEGER"),
            ("is_nap", "INTEGER NOT NULL DEFAULT 0"),
            ("stages", "TEXT"),
            ("segments", "TEXT"),
            ("details", "TEXT"),
        ),
        date_column="local_date",
        time_column="start_at",
        extra_indexes=(("nap_end", "user_id, is_nap, end_at"),),
    ),
    "workouts": TableSpec(
        name="workouts",
        columns=(
            ("workout_id", "TEXT NOT NULL"),
            ("activity_type", "TEXT NOT NULL"),
            ("start_at", "TEXT NOT NULL"),
            ("end_at", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("duration_minutes", "INTEGER NOT NULL"),
            ("distance_m", "REAL"),
            ("calories_kcal", "REAL"),
            ("avg_heart_rate_bpm", "INTEGER"),
            ("max_heart_rate_bpm", "INTEGER"),
            ("avg_pace_sec_per_km", "REAL"),
            ("max_pace_sec_per_km", "REAL"),
            ("total_steps", "INTEGER"),
            ("details", "TEXT"),
        ),
        date_column="local_date",
        time_column="start_at",
    ),
    "body_measurements": TableSpec(
        name="body_measurements",
        columns=(
            ("ts", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("weight_kg", "REAL NOT NULL"),
            ("bmi", "REAL"),
            ("body_fat_pct", "REAL"),
            ("muscle_mass_kg", "REAL"),
            ("water_pct", "REAL"),
            ("bone_mass_kg", "REAL"),
            ("visceral_fat_score", "INTEGER"),
            ("basal_metabolism_kcal", "INTEGER"),
            ("metabolic_age", "INTEGER"),
        ),
        date_column="local_date",
        time_column="ts",
    ),
    "spo2": TableSpec(
        name="spo2_samples",
        columns=(
            ("ts", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("spo2_pct", "INTEGER NOT NULL"),
        ),
        date_column="local_date",
        time_column="ts",
    ),
    "stress": TableSpec(
        name="stress_samples",
        columns=(
            ("ts", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("stress_score", "INTEGER NOT NULL"),
            ("level", "TEXT NOT NULL"),
        ),
        date_column="local_date",
        time_column="ts",
    ),
    "abnormal_heart_beat": TableSpec(
        name="abnormal_heart_beat_events",
        columns=(
            ("event_id", "TEXT NOT NULL"),
            ("start_at", "TEXT NOT NULL"),
            ("end_at", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("duration_seconds", "INTEGER NOT NULL DEFAULT 0"),
            ("threshold", "INTEGER"),
        ),
        date_column="local_date",
        time_column="start_at",
    ),
}


# Tables derived from another type's raw bucket. They have no raw_records of
# their own, so they stay out of TABLES (which drives per-type sync/diagnostics).
DERIVED_TABLES: dict[str, TableSpec] = {
    "activity_minutes": TableSpec(
        name="activity_minutes",
        columns=(
            ("ts", "TEXT NOT NULL"),
            ("local_date", "TEXT NOT NULL"),
            ("device", "TEXT"),
            ("steps", "INTEGER"),
            ("distance_m", "REAL"),
            # The dedicated "calories" series, and the calories field carried
            # by the "steps" series. Both kept: they are different upstream values.
            ("calories_kcal", "REAL"),
            ("step_calories_kcal", "REAL"),
        ),
        date_column="local_date",
        time_column="ts",
    ),
}

ALL_TABLES: dict[str, TableSpec] = {**TABLES, **DERIVED_TABLES}


_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS credentials (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        user_id TEXT NOT NULL,
        region TEXT NOT NULL,
        secret TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS raw_records (
        user_id TEXT NOT NULL,
        data_type TEXT NOT NULL,
        source_key TEXT NOT NULL,
        payload TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (user_id, data_type, source_key)
    )""",
    """CREATE TABLE IF NOT EXISTS sync_state (
        user_id TEXT NOT NULL,
        data_type TEXT NOT NULL,
        cursor_at TEXT,
        last_success_at TEXT,
        last_attempt_at TEXT,
        last_error TEXT,
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, data_type)
    )""",
    """CREATE TABLE IF NOT EXISTS sync_jobs (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        data_type TEXT NOT NULL,
        mode TEXT NOT NULL,
        start_date TEXT,
        end_date TEXT,
        priority INTEGER NOT NULL DEFAULT 100,
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    )""",
    """CREATE INDEX IF NOT EXISTS idx_sync_jobs_status
       ON sync_jobs(status, priority, created_at)""",
    """CREATE TABLE IF NOT EXISTS sync_chunks (
        job_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        records INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (job_id, seq)
    )""",
    """CREATE TABLE IF NOT EXISTS api_keys (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        prefix TEXT NOT NULL,
        digest TEXT NOT NULL UNIQUE,
        scopes TEXT NOT NULL DEFAULT 'read',
        created_at TEXT NOT NULL,
        last_used_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS schema_meta (
        version INTEGER NOT NULL
    )""",
    # --- OAuth 2.1 (MCP authorization) ---------------------------------
    """CREATE TABLE IF NOT EXISTS oauth_clients (
        client_id TEXT PRIMARY KEY,
        client_secret_hash TEXT,
        client_name TEXT,
        redirect_uris TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS oauth_codes (
        code_hash TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        redirect_uri TEXT NOT NULL,
        scope TEXT NOT NULL,
        code_challenge TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS oauth_tokens (
        token_hash TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        client_id TEXT NOT NULL,
        scope TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE INDEX IF NOT EXISTS idx_oauth_tokens_kind
       ON oauth_tokens(kind, expires_at)""",
    # Workout detail files (FDS). The decrypted bytes are the source of truth;
    # samples / track are derived from them and can be rebuilt offline.
    """CREATE TABLE IF NOT EXISTS workout_files (
        user_id TEXT NOT NULL,
        workout_id TEXT NOT NULL,
        file_type INTEGER NOT NULL,
        status TEXT NOT NULL,
        data BLOB,
        proto INTEGER,
        version INTEGER,
        parsed INTEGER NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (user_id, workout_id, file_type)
    )""",
    """CREATE TABLE IF NOT EXISTS workout_samples (
        user_id TEXT NOT NULL,
        workout_id TEXT NOT NULL,
        ts TEXT NOT NULL,
        heart_rate INTEGER,
        calorie_tick INTEGER,
        fields TEXT NOT NULL,
        PRIMARY KEY (user_id, workout_id, ts)
    )""",
    """CREATE TABLE IF NOT EXISTS workout_track (
        user_id TEXT NOT NULL,
        workout_id TEXT NOT NULL,
        ts TEXT NOT NULL,
        lat REAL NOT NULL,
        lon REAL NOT NULL,
        altitude_m REAL,
        speed_mps REAL,
        accuracy_m REAL,
        hdop REAL,
        gps_source INTEGER,
        PRIMARY KEY (user_id, workout_id, ts)
    )""",
]


def _now() -> str:
    return iso_utc(utcnow())


class Database:
    """Thread-safe handle. One connection per thread, shared file."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._local = threading.local()
        self._write_lock = threading.Lock()

    # --- connection management -----------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.path,
            timeout=30.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = self._connect()
            self._local.conn = conn
        return conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    @contextmanager
    def read_snapshot(self) -> Iterator[None]:
        """Keep related reads consistent without acquiring the writer lock."""
        conn = self.conn
        if conn.in_transaction:
            yield
            return
        with conn:
            conn.execute("BEGIN")
            yield

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.conn
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    def init(self) -> None:
        with self.transaction() as conn:
            for statement in _SCHEMA:
                conn.execute(statement)
            for spec in ALL_TABLES.values():
                conn.execute(spec.ddl())
                for index in spec.index_ddls():
                    conn.execute(index)
            for spec in ALL_TABLES.values():
                existing = {
                    col["name"] for col in conn.execute(f"PRAGMA table_info({spec.name})")
                }
                for name, sql_type in spec.columns:
                    if name not in existing:
                        conn.execute(f"ALTER TABLE {spec.name} ADD COLUMN {name} {sql_type}")
            row = conn.execute("SELECT version FROM schema_meta").fetchone()
            if row is None:
                conn.execute("INSERT INTO schema_meta(version) VALUES (?)", (SCHEMA_VERSION,))
            elif int(row["version"]) < SCHEMA_VERSION:
                previous = int(row["version"])
                pending: set[str] = set()
                for version, types in REPARSE_ON_UPGRADE.items():
                    if previous < version <= SCHEMA_VERSION:
                        pending.update(types)
                if pending:
                    current = conn.execute(
                        "SELECT value FROM app_settings WHERE key = ?", (REPARSE_PENDING_KEY,)
                    ).fetchone()
                    if current:
                        pending.update(json.loads(current["value"]))
                    conn.execute(
                        "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                        "updated_at = excluded.updated_at",
                        (REPARSE_PENDING_KEY, json.dumps(sorted(pending)), _now()),
                    )
                conn.execute("UPDATE schema_meta SET version = ?", (SCHEMA_VERSION,))

    def pending_reparse(self) -> list[str]:
        value = self.get_setting(REPARSE_PENDING_KEY)
        return list(json.loads(value)) if value else []

    def clear_pending_reparse(self, done: Iterable[str]) -> None:
        """Drop finished types; anything queued meanwhile stays queued."""
        done_set = set(done)
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (REPARSE_PENDING_KEY,)
            ).fetchone()
            if not row:
                return
            left = sorted(set(json.loads(row["value"])) - done_set)
            if left:
                conn.execute(
                    "UPDATE app_settings SET value = ?, updated_at = ? WHERE key = ?",
                    (json.dumps(left), _now(), REPARSE_PENDING_KEY),
                )
            else:
                conn.execute("DELETE FROM app_settings WHERE key = ?", (REPARSE_PENDING_KEY,))

    # --- generic helpers -------------------------------------------------

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    # --- business writes -------------------------------------------------

    def upsert(self, data_type: str, records: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Idempotent write. Returns counts of rows seen vs. rows actually changed."""
        spec = ALL_TABLES[data_type]
        rows = list(records)
        if not rows:
            return {"records": 0, "changed": 0, "unchanged": 0}
        now = _now()
        payload = []
        columns = spec.insert_columns
        for record in rows:
            values = []
            for column in columns:
                if column == "created_at" or column == "updated_at":
                    values.append(now)
                elif column == "source":
                    values.append(record.get("source") or "mi_fitness")
                elif column == "user_id":
                    values.append(record["user_id"])
                elif column == "id":
                    values.append(record["id"])
                else:
                    values.append(record.get(column))
            payload.append(tuple(values))
        with self.transaction() as conn:
            before = conn.total_changes
            conn.executemany(spec.upsert_sql, payload)
            changed = conn.total_changes - before
        return {
            "records": len(payload),
            "changed": changed,
            "unchanged": len(payload) - changed,
        }

    def save_raw(
        self,
        user_id: str,
        data_type: str,
        items: Iterable[dict[str, Any]],
        source: str | None = None,
    ) -> int:
        """Keep the untouched upstream JSON, keyed by its own natural key.

        ``source`` names the upstream series inside a shared bucket (``steps``
        vs ``calories``, ``heart_rate`` vs ``resting_heart_rate``). Two series
        can share the same ``time`` value, so the series is part of the key —
        otherwise one silently overwrites the other.

        This is the safety net: if a parser field name changes, the original is
        still on disk and a re-parse is possible without another cloud request.
        """
        now = _now()
        rows = []
        for item in items:
            base = str(
                item.get("time")
                or item.get("sid")
                or item.get("id")
                or item.get("key")
                or json.dumps(item, sort_keys=True)[:64]
            )
            device = item.get("sid")
            if source and device:
                # Several devices (band, phone app, ...) report the same minute;
                # without the device in the key one silently overwrites another.
                source_key = f"{source}|{device}|{base}"
            elif source:
                source_key = f"{source}|{base}"
            else:
                source_key = base
            rows.append(
                (
                    user_id,
                    data_type,
                    source_key,
                    json.dumps(item, ensure_ascii=False, separators=(",", ":")),
                    now,
                )
            )
        if not rows:
            return 0
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO raw_records (user_id, data_type, source_key, payload, fetched_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id, data_type, source_key) DO UPDATE SET "
                "payload = excluded.payload, fetched_at = excluded.fetched_at "
                "WHERE payload IS NOT excluded.payload",
                rows,
            )
        return len(rows)

    def delete_ids(self, table: str, user_id: str, ids: Iterable[str]) -> int:
        if table not in {spec.name for spec in ALL_TABLES.values()}:
            raise ValueError(table)
        wanted = [(user_id, value) for value in ids]
        if not wanted:
            return 0
        with self.transaction() as conn:
            before = conn.total_changes
            conn.executemany(f"DELETE FROM {table} WHERE user_id = ? AND id = ?", wanted)
            return conn.total_changes - before

    def rekey_raw_with_device(self, batch: int = 5000) -> int:
        """Rewrite pre-v4 ``series|time`` keys to ``series|device|time``.

        Old rows already lost any second device for the same minute; that part
        can only come back from a re-fetch. This keeps what is there and stops
        new syncs from writing a duplicate under the new key format.
        """
        moved = 0
        last_rowid = 0
        while True:
            rows = self.query(
                "SELECT rowid, source_key, payload FROM raw_records "
                "WHERE rowid > ? AND source_key LIKE '%|%' AND source_key NOT LIKE '%|%|%' "
                "ORDER BY rowid LIMIT ?",
                (last_rowid, batch),
            )
            if not rows:
                break
            last_rowid = rows[-1]["rowid"]
            updates = []
            for row in rows:
                try:
                    device = json.loads(row["payload"]).get("sid")
                except (TypeError, ValueError, AttributeError):
                    device = None
                if not device:
                    continue
                source, base = row["source_key"].split("|", 1)
                updates.append((f"{source}|{device}|{base}", row["rowid"]))
            if updates:
                with self.transaction() as conn:
                    conn.executemany(
                        "UPDATE OR IGNORE raw_records SET source_key = ? WHERE rowid = ?", updates
                    )
                moved += len(updates)
        return moved

    # --- workout detail files ---------------------------------------------

    def workout_file_states(self, user_id: str, workout_id: str) -> dict[int, dict[str, Any]]:
        rows = self.query(
            "SELECT file_type, status, proto, version, parsed, attempts, error, fetched_at, "
            "LENGTH(data) AS size FROM workout_files WHERE user_id = ? AND workout_id = ?",
            (user_id, workout_id),
        )
        return {int(row["file_type"]): row for row in rows}

    def save_workout_file(
        self,
        user_id: str,
        workout_id: str,
        file_type: int,
        status: str,
        data: bytes | None = None,
        error: str | None = None,
    ) -> None:
        proto = data[6] if data and len(data) > 6 else None
        version = data[5] if data and len(data) > 5 else None
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO workout_files (user_id, workout_id, file_type, status, data, proto, "
                "version, parsed, attempts, error, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?) "
                "ON CONFLICT(user_id, workout_id, file_type) DO UPDATE SET "
                "status = excluded.status, "
                "data = COALESCE(excluded.data, workout_files.data), "
                "proto = COALESCE(excluded.proto, workout_files.proto), "
                "version = COALESCE(excluded.version, workout_files.version), "
                "attempts = workout_files.attempts + 1, "
                "error = excluded.error, fetched_at = excluded.fetched_at",
                (user_id, workout_id, file_type, status, data, proto, version, error, _now()),
            )

    def replace_workout_samples(
        self, user_id: str, workout_id: str, rows: list[tuple[str, int | None, int | None, str]]
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM workout_samples WHERE user_id = ? AND workout_id = ?",
                (user_id, workout_id),
            )
            conn.executemany(
                "INSERT INTO workout_samples (user_id, workout_id, ts, heart_rate, calorie_tick, fields) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(user_id, workout_id, *row) for row in rows],
            )
            conn.execute(
                "UPDATE workout_files SET parsed = 1 WHERE user_id = ? AND workout_id = ? AND file_type = 0",
                (user_id, workout_id),
            )

    def replace_workout_track(self, user_id: str, workout_id: str, rows: list[tuple]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM workout_track WHERE user_id = ? AND workout_id = ?",
                (user_id, workout_id),
            )
            conn.executemany(
                "INSERT INTO workout_track (user_id, workout_id, ts, lat, lon, altitude_m, speed_mps, "
                "accuracy_m, hdop, gps_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(user_id, workout_id, *row) for row in rows],
            )
            conn.execute(
                "UPDATE workout_files SET parsed = 1 WHERE user_id = ? AND workout_id = ? AND file_type = 2",
                (user_id, workout_id),
            )

    # --- sync state ------------------------------------------------------

    def get_sync_state(self, user_id: str, data_type: str) -> dict[str, Any] | None:
        return self.query_one(
            "SELECT * FROM sync_state WHERE user_id = ? AND data_type = ?",
            (user_id, data_type),
        )

    def list_sync_states(self, user_id: str) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM sync_state WHERE user_id = ? ORDER BY data_type",
            (user_id,),
        )

    def touch_sync_attempt(self, user_id: str, data_type: str) -> None:
        now = _now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO sync_state (user_id, data_type, last_attempt_at, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(user_id, data_type) DO UPDATE SET "
                "last_attempt_at = excluded.last_attempt_at, updated_at = excluded.updated_at",
                (user_id, data_type, now, now),
            )

    def mark_sync_success(self, user_id: str, data_type: str, cursor_at: str | None) -> None:
        now = _now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO sync_state "
                "(user_id, data_type, cursor_at, last_success_at, last_attempt_at, "
                " last_error, consecutive_failures, updated_at) "
                "VALUES (?, ?, ?, ?, ?, NULL, 0, ?) "
                "ON CONFLICT(user_id, data_type) DO UPDATE SET "
                "cursor_at = CASE "
                "  WHEN excluded.cursor_at IS NULL THEN sync_state.cursor_at "
                "  WHEN sync_state.cursor_at IS NULL THEN excluded.cursor_at "
                "  WHEN excluded.cursor_at > sync_state.cursor_at THEN excluded.cursor_at "
                "  ELSE sync_state.cursor_at END, "
                "last_success_at = excluded.last_success_at, "
                "last_attempt_at = excluded.last_attempt_at, "
                "last_error = NULL, consecutive_failures = 0, updated_at = excluded.updated_at",
                (user_id, data_type, cursor_at, now, now, now),
            )

    def mark_sync_failure(self, user_id: str, data_type: str, error: str) -> None:
        now = _now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO sync_state "
                "(user_id, data_type, last_attempt_at, last_error, consecutive_failures, updated_at) "
                "VALUES (?, ?, ?, ?, 1, ?) "
                "ON CONFLICT(user_id, data_type) DO UPDATE SET "
                "last_attempt_at = excluded.last_attempt_at, "
                "last_error = excluded.last_error, "
                "consecutive_failures = sync_state.consecutive_failures + 1, "
                "updated_at = excluded.updated_at",
                (user_id, data_type, now, error[:500], now),
            )

    # --- jobs ------------------------------------------------------------

    def create_job(
        self,
        user_id: str,
        data_type: str,
        *,
        mode: str = "incremental",
        start_date: str | None = None,
        end_date: str | None = None,
        priority: int = 100,
    ) -> str:
        job_id = uuid.uuid4().hex
        with self.transaction() as conn:
            # Collapse duplicates: an identical pending job for the same type is reused.
            existing = conn.execute(
                "SELECT id FROM sync_jobs WHERE user_id = ? AND data_type = ? "
                "AND status = 'pending' AND mode = ? "
                "AND IFNULL(start_date,'') = IFNULL(?,'') "
                "AND IFNULL(end_date,'') = IFNULL(?,'')",
                (user_id, data_type, mode, start_date, end_date),
            ).fetchone()
            if existing is not None:
                return str(existing["id"])
            conn.execute(
                "INSERT INTO sync_jobs "
                "(id, user_id, data_type, mode, start_date, end_date, priority, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                (job_id, user_id, data_type, mode, start_date, end_date, priority, _now()),
            )
        return job_id

    def claim_job(self) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM sync_jobs WHERE status = 'pending' "
                "ORDER BY priority ASC, created_at ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE sync_jobs SET status = 'running', started_at = ?, attempts = attempts + 1 "
                "WHERE id = ?",
                (_now(), row["id"]),
            )
            job = dict(row)
            job["status"] = "running"
            job["attempts"] = int(row["attempts"]) + 1
            return job

    def finish_job(self, job_id: str, status: str, error: str | None = None) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE sync_jobs SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                (status, (error or "")[:500] or None, _now(), job_id),
            )

    def requeue_job(self, job_id: str, error: str | None = None, *, bump_priority: int = 200) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE sync_jobs SET status = 'pending', error = ?, started_at = NULL, "
                "priority = ? WHERE id = ?",
                ((error or "")[:500] or None, bump_priority, job_id),
            )

    def recover_interrupted_jobs(self) -> int:
        """Worker restart: running jobs and chunks go back to pending."""
        with self.transaction() as conn:
            jobs = conn.execute(
                "SELECT id FROM sync_jobs WHERE status = 'running'"
            ).fetchall()
            for row in jobs:
                conn.execute(
                    "UPDATE sync_jobs SET status = 'pending', started_at = NULL WHERE id = ?",
                    (row["id"],),
                )
                conn.execute(
                    "UPDATE sync_chunks SET status = 'pending', error = NULL WHERE job_id = ? "
                    "AND status = 'running'",
                    (row["id"],),
                )
        return len(jobs)

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM sync_jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        )

    def job_detail(self, job_id: str) -> dict[str, Any] | None:
        job = self.query_one("SELECT * FROM sync_jobs WHERE id = ?", (job_id,))
        if job is None:
            return None
        job["chunks"] = self.query(
            "SELECT * FROM sync_chunks WHERE job_id = ? ORDER BY seq", (job_id,)
        )
        return job

    # --- chunks ----------------------------------------------------------

    def ensure_chunks(self, job_id: str, ranges: list[tuple[str, str]]) -> None:
        now = _now()
        with self.transaction() as conn:
            for seq, (start, end) in enumerate(ranges):
                conn.execute(
                    "INSERT INTO sync_chunks (job_id, seq, start_date, end_date, status, updated_at) "
                    "VALUES (?, ?, ?, ?, 'pending', ?) "
                    "ON CONFLICT(job_id, seq) DO NOTHING",
                    (job_id, seq, start, end, now),
                )

    def pending_chunks(self, job_id: str) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM sync_chunks WHERE job_id = ? AND status != 'done' ORDER BY seq",
            (job_id,),
        )

    def mark_chunk(
        self, job_id: str, seq: int, status: str, records: int = 0, error: str | None = None
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE sync_chunks SET status = ?, records = ?, error = ?, updated_at = ? "
                "WHERE job_id = ? AND seq = ?",
                (status, records, (error or "")[:500] or None, _now(), job_id, seq),
            )

    def reset_chunk(self, job_id: str, seq: int) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE sync_chunks SET status = 'pending', error = NULL, updated_at = ? "
                "WHERE job_id = ? AND seq = ?",
                (_now(), job_id, seq),
            )

    # --- settings & keys -------------------------------------------------

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.query_one("SELECT value FROM app_settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, _now()),
            )

    def list_api_keys(self) -> list[dict[str, Any]]:
        return self.query(
            "SELECT id, name, prefix, scopes, created_at, last_used_at "
            "FROM api_keys ORDER BY created_at"
        )

    def add_api_key(self, name: str, prefix: str, digest: str, scopes: str) -> str:
        key_id = uuid.uuid4().hex
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO api_keys (id, name, prefix, digest, scopes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (key_id, name, prefix, digest, scopes, _now()),
            )
        return key_id

    def find_api_key(self, digest: str) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM api_keys WHERE digest = ?", (digest,))

    def touch_api_key(self, key_id: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE api_keys SET last_used_at = ? WHERE id = ?", (_now(), key_id)
            )

    def delete_api_key(self, key_id: str) -> bool:
        with self.transaction() as conn:
            cursor = conn.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
        return cursor.rowcount > 0

    # --- credentials -----------------------------------------------------

    def save_credentials(self, user_id: str, region: str, secret: str) -> None:
        now = _now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO credentials (id, user_id, region, secret, created_at, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET user_id = excluded.user_id, "
                "region = excluded.region, secret = excluded.secret, "
                "updated_at = excluded.updated_at",
                (user_id, region, secret, now, now),
            )

    def load_credentials(self) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM credentials WHERE id = 1")

    def clear_credentials(self) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM credentials WHERE id = 1")

    # --- maintenance -----------------------------------------------------

    def coverage(self, user_id: str) -> list[dict[str, Any]]:
        """First/last timestamp and row count per data type."""
        out: list[dict[str, Any]] = []
        for name, spec in TABLES.items():
            row = self.query_one(
                f"SELECT COUNT(*) AS rows, MIN({spec.time_column}) AS first, "
                f"MAX({spec.time_column}) AS last FROM {spec.name} WHERE user_id = ?",
                (user_id,),
            )
            out.append(
                {
                    "data_type": name,
                    "rows": int(row["rows"]) if row else 0,
                    "first": row["first"] if row else None,
                    "last": row["last"] if row else None,
                }
            )
        return out


def parse_json_column(value: Any) -> Any:
    if value is None or value == "":
        return None
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return None



