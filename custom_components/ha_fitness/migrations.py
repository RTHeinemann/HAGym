"""SQLite schema migrations for HAGym."""
from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

from .const import (
    DEFAULT_METRIC_TYPE,
    DEFAULT_EQUIPMENT,
    DEFAULT_EXERCISE_MUSCLE_GROUP_MAP,
    DEFAULT_EXERCISE_EQUIPMENT_MAP,
    DEFAULT_EXERCISES,
    DEFAULT_MUSCLE_GROUPS,
    LEGACY_USER_ID,
    LEGACY_USER_NAME,
)

SCHEMA_VERSION = 19


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply all pending schema migrations."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
        """
    )

    row = conn.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
    current_version = int(row["version"] or 0)

    if current_version < 1:
        _apply_v1(conn)
        current_version = 1

    if current_version < 2:
        _apply_v2(conn)
        current_version = 2

    if current_version < 3:
        _apply_v3(conn)
        current_version = 3

    if current_version < 4:
        _apply_v4(conn)
        current_version = 4

    if current_version < 5:
        _apply_v5(conn)
        current_version = 5

    if current_version < 6:
        _apply_v6(conn)
        current_version = 6

    if current_version < 7:
        _apply_v7(conn)
        current_version = 7

    if current_version < 8:
        _apply_v8(conn)

    if current_version < 9:
        _apply_v9(conn)

    if current_version < 10:
        _apply_v10(conn)

    if current_version < 11:
        _apply_v11(conn)

    if current_version < 12:
        _apply_v12(conn)

    if current_version < 13:
        _apply_v13(conn)

    if current_version < 14:
        _apply_v14(conn)

    if current_version < 15:
        _apply_v15(conn)

    if current_version < 16:
        _apply_v16(conn)

    if current_version < 17:
        _apply_v17(conn)

    if current_version < 18:
        _apply_v18(conn)

    if current_version < 19:
        _apply_v19(conn)


def _apply_v1(conn: sqlite3.Connection) -> None:
    """Create initial workouts and set logs schema."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS workouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS set_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workout_id INTEGER,
            exercise TEXT NOT NULL,
            weight REAL NOT NULL,
            reps INTEGER NOT NULL,
            volume REAL NOT NULL,
            notes TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(workout_id) REFERENCES workouts(id)
        );

        CREATE INDEX IF NOT EXISTS idx_set_logs_exercise_created_at
            ON set_logs(exercise, created_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_created_at
            ON set_logs(created_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_workout_id
            ON set_logs(workout_id);
        CREATE INDEX IF NOT EXISTS idx_workouts_started_at
            ON workouts(started_at);
        """
    )
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (1, datetime.now(timezone.utc).isoformat()),
    )


def _apply_v2(conn: sqlite3.Connection) -> None:
    """Add user-aware schema and backfill legacy ownership."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            display_name TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """
    )

    if not _column_exists(conn, "workouts", "user_id"):
        conn.execute("ALTER TABLE workouts ADD COLUMN user_id TEXT")

    if not _column_exists(conn, "set_logs", "user_id"):
        conn.execute("ALTER TABLE set_logs ADD COLUMN user_id TEXT")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO users(id, display_name, enabled, created_at)
        VALUES(?, ?, 1, ?)
        """,
        (LEGACY_USER_ID, LEGACY_USER_NAME, now),
    )

    conn.execute(
        "UPDATE workouts SET user_id = ? WHERE user_id IS NULL",
        (LEGACY_USER_ID,),
    )
    conn.execute(
        "UPDATE set_logs SET user_id = ? WHERE user_id IS NULL",
        (LEGACY_USER_ID,),
    )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_workouts_user_id_started_at
            ON workouts(user_id, started_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_user_id_created_at
            ON set_logs(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_user_id_exercise_created_at
            ON set_logs(user_id, exercise, created_at);
        """
    )

    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (2, now),
    )


def _apply_v3(conn: sqlite3.Connection) -> None:
    """Add exercises catalog and set_logs.exercise_id with backfill."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS exercises (
            id TEXT PRIMARY KEY,
            name_en TEXT NOT NULL,
            name_de TEXT,
            muscle_group TEXT,
            equipment TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )

    if not _column_exists(conn, "set_logs", "exercise_id"):
        conn.execute("ALTER TABLE set_logs ADD COLUMN exercise_id TEXT")

    now = datetime.now(timezone.utc).isoformat()
    for exercise in DEFAULT_EXERCISES:
        conn.execute(
            """
            INSERT INTO exercises(id, name_en, name_de, muscle_group, equipment, enabled, sort_order, created_at)
            VALUES(?, ?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name_en = excluded.name_en,
                name_de = excluded.name_de,
                muscle_group = excluded.muscle_group,
                equipment = COALESCE(exercises.equipment, excluded.equipment),
                enabled = 1,
                sort_order = excluded.sort_order
            """,
            (
                str(exercise["id"]),
                str(exercise["name_en"]),
                exercise["name_de"],
                exercise["muscle_group"],
                exercise["equipment"],
                int(exercise["sort_order"]),
                now,
            ),
        )

    conn.execute(
        """
        UPDATE set_logs
        SET exercise_id = CASE lower(trim(exercise))
            WHEN 'bench press' THEN 'bench_press'
            WHEN 'bankdrücken' THEN 'bench_press'
            WHEN 'bench_press' THEN 'bench_press'
            WHEN 'squat' THEN 'squat'
            WHEN 'kniebeuge' THEN 'squat'
            WHEN 'deadlift' THEN 'deadlift'
            WHEN 'kreuzheben' THEN 'deadlift'
            WHEN 'shoulder press' THEN 'shoulder_press'
            WHEN 'schulterdrücken' THEN 'shoulder_press'
            WHEN 'shoulder_press' THEN 'shoulder_press'
            WHEN 'row' THEN 'row'
            WHEN 'rudern' THEN 'row'
            WHEN 'lat pulldown' THEN 'lat_pulldown'
            WHEN 'lat_pulldown' THEN 'lat_pulldown'
            WHEN 'latzug' THEN 'lat_pulldown'
            WHEN 'bicep curl' THEN 'bicep_curl'
            WHEN 'bizepscurls' THEN 'bicep_curl'
            WHEN 'bicep_curl' THEN 'bicep_curl'
            WHEN 'tricep pushdown' THEN 'tricep_pushdown'
            WHEN 'trizepsdrücken' THEN 'tricep_pushdown'
            WHEN 'tricep_pushdown' THEN 'tricep_pushdown'
            ELSE exercise_id
        END
        WHERE exercise_id IS NULL
        """
    )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_set_logs_exercise_id_created_at
            ON set_logs(exercise_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_user_id_exercise_id_created_at
            ON set_logs(user_id, exercise_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_exercises_enabled_sort_order
            ON exercises(enabled, sort_order, name_en);
        """
    )

    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (3, now),
    )


def _apply_v4(conn: sqlite3.Connection) -> None:
    """Add equipment catalog and equipment relations for exercises/set logs."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS equipment (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT,
            icon TEXT,
            location TEXT,
            enabled INTEGER DEFAULT 1,
            sort_order INTEGER DEFAULT 100,
            created_at TEXT NOT NULL
        );
        """
    )

    if not _column_exists(conn, "exercises", "equipment_id"):
        conn.execute("ALTER TABLE exercises ADD COLUMN equipment_id TEXT")

    if not _column_exists(conn, "set_logs", "equipment_id"):
        conn.execute("ALTER TABLE set_logs ADD COLUMN equipment_id TEXT")

    now = datetime.now(timezone.utc).isoformat()
    for item in DEFAULT_EQUIPMENT:
        conn.execute(
            """
            INSERT INTO equipment(id, name, description, icon, location, enabled, sort_order, created_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                description = COALESCE(equipment.description, excluded.description),
                icon = COALESCE(equipment.icon, excluded.icon),
                location = COALESCE(equipment.location, excluded.location),
                enabled = COALESCE(equipment.enabled, excluded.enabled),
                sort_order = excluded.sort_order
            """,
            (
                str(item["id"]),
                str(item["name"]),
                item["description"],
                item["icon"],
                item["location"],
                1 if bool(item.get("enabled", True)) else 0,
                int(item.get("sort_order", 100)),
                now,
            ),
        )

    for exercise_id, equipment_id in DEFAULT_EXERCISE_EQUIPMENT_MAP.items():
        conn.execute(
            """
            UPDATE exercises
            SET equipment_id = ?
            WHERE id = ?
              AND (equipment_id IS NULL OR TRIM(equipment_id) = '')
            """,
            (equipment_id, exercise_id),
        )

    conn.execute(
        """
        UPDATE set_logs
        SET equipment_id = (
            SELECT e.equipment_id
            FROM exercises e
            WHERE e.id = set_logs.exercise_id
            LIMIT 1
        )
        WHERE (equipment_id IS NULL OR TRIM(equipment_id) = '')
          AND exercise_id IS NOT NULL
        """
    )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_equipment_enabled_sort_order
            ON equipment(enabled, sort_order, name);
        CREATE INDEX IF NOT EXISTS idx_exercises_equipment_id
            ON exercises(equipment_id);
        CREATE INDEX IF NOT EXISTS idx_set_logs_equipment_id_created_at
            ON set_logs(equipment_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_user_id_equipment_id_created_at
            ON set_logs(user_id, equipment_id, created_at);
        """
    )

    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (4, now),
    )


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    pragma_sql_by_table = {
        "workouts": "PRAGMA table_info(workouts)",
        "set_logs": "PRAGMA table_info(set_logs)",
        "exercises": "PRAGMA table_info(exercises)",
        "equipment": "PRAGMA table_info(equipment)",
        "muscle_groups": "PRAGMA table_info(muscle_groups)",
        "exercise_muscle_groups": "PRAGMA table_info(exercise_muscle_groups)",
        "users": "PRAGMA table_info(users)",
    }
    pragma_sql = pragma_sql_by_table.get(table)
    if pragma_sql is None:
        raise ValueError(f"Unsupported table for schema inspection: {table}")
    rows = conn.execute(pragma_sql).fetchall()
    return any(row["name"] == column for row in rows)


def _apply_v5(conn: sqlite3.Connection) -> None:
    """Add muscle group catalog and exercise-to-muscle mapping relations."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS muscle_groups (
            id TEXT PRIMARY KEY,
            name_en TEXT NOT NULL,
            name_de TEXT,
            description TEXT,
            icon TEXT,
            body_region TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER NOT NULL DEFAULT 100,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS exercise_muscle_groups (
            exercise_id TEXT NOT NULL,
            muscle_group_id TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'primary',
            weight_factor REAL NOT NULL DEFAULT 1.0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (exercise_id, muscle_group_id)
        );
        """
    )

    now = datetime.now(timezone.utc).isoformat()

    for group in DEFAULT_MUSCLE_GROUPS:
        conn.execute(
            """
            INSERT INTO muscle_groups(
                id, name_en, name_de, description, icon, body_region, enabled, sort_order, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (
                str(group["id"]),
                str(group["name_en"]),
                group.get("name_de"),
                group.get("description"),
                group.get("icon"),
                group.get("body_region"),
                1 if bool(group.get("enabled", True)) else 0,
                int(group.get("sort_order", 100)),
                now,
                now,
            ),
        )

    for exercise_id, mappings in DEFAULT_EXERCISE_MUSCLE_GROUP_MAP.items():
        for mapping in mappings:
            conn.execute(
                """
                INSERT INTO exercise_muscle_groups(
                    exercise_id, muscle_group_id, role, weight_factor, created_at, updated_at
                )
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(exercise_id, muscle_group_id) DO NOTHING
                """,
                (
                    exercise_id,
                    str(mapping["muscle_group_id"]),
                    str(mapping.get("role") or "primary"),
                    float(mapping.get("weight_factor", 1.0)),
                    now,
                    now,
                ),
            )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_muscle_groups_enabled_sort_order
            ON muscle_groups(enabled, sort_order, name_en);
        CREATE INDEX IF NOT EXISTS idx_exercise_muscle_groups_exercise_id
            ON exercise_muscle_groups(exercise_id);
        CREATE INDEX IF NOT EXISTS idx_exercise_muscle_groups_muscle_group_id
            ON exercise_muscle_groups(muscle_group_id);
        """
    )

    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (5, now),
    )


def _apply_v6(conn: sqlite3.Connection) -> None:
    """Add workout/set management columns used by editable workout history."""
    if not _column_exists(conn, "workouts", "ended_at"):
        conn.execute("ALTER TABLE workouts ADD COLUMN ended_at TEXT")
    if not _column_exists(conn, "workouts", "status"):
        conn.execute("ALTER TABLE workouts ADD COLUMN status TEXT")
    if not _column_exists(conn, "workouts", "notes"):
        conn.execute("ALTER TABLE workouts ADD COLUMN notes TEXT")
    if not _column_exists(conn, "workouts", "updated_at"):
        conn.execute("ALTER TABLE workouts ADD COLUMN updated_at TEXT")

    if not _column_exists(conn, "set_logs", "updated_at"):
        conn.execute("ALTER TABLE set_logs ADD COLUMN updated_at TEXT")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        UPDATE workouts
        SET ended_at = COALESCE(ended_at, finished_at)
        WHERE ended_at IS NULL
          AND finished_at IS NOT NULL
        """
    )
    conn.execute(
        """
        UPDATE workouts
        SET status = CASE
            WHEN COALESCE(ended_at, finished_at) IS NULL THEN 'active'
            ELSE 'completed'
        END
        WHERE status IS NULL OR TRIM(status) = ''
        """
    )
    conn.execute(
        """
        UPDATE workouts
        SET updated_at = COALESCE(updated_at, ended_at, finished_at, started_at, created_at, ?)
        WHERE updated_at IS NULL OR TRIM(updated_at) = ''
        """,
        (now,),
    )
    conn.execute(
        """
        UPDATE set_logs
        SET updated_at = COALESCE(updated_at, created_at, ?)
        WHERE updated_at IS NULL OR TRIM(updated_at) = ''
        """,
        (now,),
    )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_workouts_user_id_started_at_desc
            ON workouts(user_id, started_at DESC);
        CREATE INDEX IF NOT EXISTS idx_workouts_status_started_at
            ON workouts(status, started_at);
        CREATE INDEX IF NOT EXISTS idx_set_logs_workout_created_at
            ON set_logs(workout_id, created_at);
        """
    )

    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (6, now),
    )


def _apply_v7(conn: sqlite3.Connection) -> None:
    """Add metric type and optional activity fields to exercises/set logs."""
    if not _column_exists(conn, "exercises", "metric_type"):
        conn.execute(
            f"ALTER TABLE exercises ADD COLUMN metric_type TEXT NOT NULL DEFAULT '{DEFAULT_METRIC_TYPE}'"
        )

    set_log_columns: list[tuple[str, str]] = [
        ("metric_type", f"TEXT NOT NULL DEFAULT '{DEFAULT_METRIC_TYPE}'"),
        ("duration_seconds", "INTEGER"),
        ("distance_m", "REAL"),
        ("calories", "REAL"),
        ("steps", "INTEGER"),
        ("avg_heart_rate", "REAL"),
        ("max_heart_rate", "REAL"),
        ("avg_power_watts", "REAL"),
        ("max_power_watts", "REAL"),
        ("avg_speed_mps", "REAL"),
        ("load_score", "REAL"),
        ("intensity", "TEXT"),
        ("source", "TEXT"),
        ("added_weight", "REAL"),
    ]
    for column_name, column_def in set_log_columns:
        if not _column_exists(conn, "set_logs", column_name):
            conn.execute(f"ALTER TABLE set_logs ADD COLUMN {column_name} {column_def}")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        UPDATE exercises
        SET metric_type = ?
        WHERE metric_type IS NULL OR TRIM(metric_type) = ''
        """,
        (DEFAULT_METRIC_TYPE,),
    )
    conn.execute(
        """
        UPDATE set_logs
        SET metric_type = ?
        WHERE metric_type IS NULL OR TRIM(metric_type) = ''
        """,
        (DEFAULT_METRIC_TYPE,),
    )
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (8, now),
    )


def _apply_v8(conn: sqlite3.Connection) -> None:
    """Add multilingual equipment names with safe backfill behavior."""
    if not _column_exists(conn, "equipment", "name_en"):
        conn.execute("ALTER TABLE equipment ADD COLUMN name_en TEXT")
    if not _column_exists(conn, "equipment", "name_de"):
        conn.execute("ALTER TABLE equipment ADD COLUMN name_de TEXT")

    now = datetime.now(timezone.utc).isoformat()

    # Fill known defaults first so German/English canonical names are present.
    for item in DEFAULT_EQUIPMENT:
        equipment_id = str(item["id"])
        default_name_en = str(item.get("name_en") or item.get("name") or equipment_id)
        default_name_de = str(item.get("name_de") or item.get("name") or default_name_en)
        conn.execute(
            """
            UPDATE equipment
            SET
                name_en = CASE
                    WHEN name_en IS NULL OR TRIM(name_en) = '' THEN ?
                    ELSE name_en
                END,
                name_de = CASE
                    WHEN name_de IS NULL OR TRIM(name_de) = '' THEN ?
                    ELSE name_de
                END
            WHERE id = ?
            """,
            (default_name_en, default_name_de, equipment_id),
        )

    # Backward-compatible fill for user-created rows: copy existing legacy name.
    conn.execute(
        """
        UPDATE equipment
        SET name_en = name
        WHERE (name_en IS NULL OR TRIM(name_en) = '')
          AND name IS NOT NULL
          AND TRIM(name) != ''
        """
    )
    conn.execute(
        """
        UPDATE equipment
        SET name_de = name
        WHERE (name_de IS NULL OR TRIM(name_de) = '')
          AND name IS NOT NULL
          AND TRIM(name) != ''
        """
    )

    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (8, now),
    )


def _apply_v9(conn: sqlite3.Connection) -> None:
    """Add bodyweight support columns to exercises table.

    Prepares for future body-weight-aware volume calculations without
    changing current behavior. Existing exercises get defaults that keep
    them functioning unchanged.
    """
    if not _column_exists(conn, "exercises", "uses_bodyweight"):
        conn.execute(
            "ALTER TABLE exercises ADD COLUMN uses_bodyweight INTEGER NOT NULL DEFAULT 0"
        )

    if not _column_exists(conn, "exercises", "bodyweight_factor"):
        conn.execute(
            "ALTER TABLE exercises ADD COLUMN bodyweight_factor REAL NOT NULL DEFAULT 1.0"
        )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (9, now),
    )


def _apply_v10(conn: sqlite3.Connection) -> None:
    """Bind HAGym persons to Home Assistant users.

    HAGym no longer tracks its own user list — the users table becomes a
    thin cache of the HA users that HAGym has seen so far, keyed by the
    HA user id (uuid). Adds optional ha_username for display fallback.
    """
    if not _column_exists(conn, "users", "ha_username"):
        conn.execute("ALTER TABLE users ADD COLUMN ha_username TEXT")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (10, now),
    )


def _apply_v11(conn: sqlite3.Connection) -> None:
    """Add per-user bodyweight column and bodyweight history table.

    The bodyweight column stores each user's current body weight in kg.
    The bodyweight_history table records every change so dashboards can
    show weight trends over time.
    """
    if not _column_exists(conn, "users", "bodyweight"):
        conn.execute("ALTER TABLE users ADD COLUMN bodyweight REAL")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bodyweight_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            weight_kg REAL NOT NULL,
            created_at TEXT NOT NULL,
            source TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bodyweight_history_user_created "
        "ON bodyweight_history(user_id, created_at)"
    )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (11, now),
    )


def _apply_v12(conn: sqlite3.Connection) -> None:
    """Add double-count flag for two-sided strength exercises.

    Exercises marked as ``doppel_zaehlen`` count the entered weight twice
    toward volume (e.g. dumbbell curls with two dumbbells). One-sided
    exercises keep the default and count the weight once. Existing
    exercises default to 0 so current data and behavior are unchanged.
    """
    _table_exists_sql = (
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exercises'"
    )
    if conn.execute(_table_exists_sql).fetchone() is not None:
        if not _column_exists(conn, "exercises", "doppel_zaehlen"):
            conn.execute(
                "ALTER TABLE exercises ADD COLUMN doppel_zaehlen INTEGER NOT NULL DEFAULT 0"
            )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (12, now),
    )


def _apply_v14(conn: sqlite3.Connection) -> None:
    """Add per-user body metric history (InBody-style metrics).

    The v11 bodyweight column/history stays the source of truth for weight.
    This table holds the remaining per-user metrics (height, body fat percent,
    muscle mass, visceral fat level) in long format: one row per measurement
    per metric, so trends stay queryable and new metrics need no schema change.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_metric_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            metric TEXT NOT NULL,
            value REAL NOT NULL,
            recorded_at TEXT NOT NULL,
            source TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_body_metric_history_user_metric_created "
        "ON body_metric_history(user_id, metric, recorded_at)"
    )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (14, now),
    )


def _apply_v15(conn: sqlite3.Connection) -> None:
    """Add per-user body metric goals (target values, one row per metric).

    Long format mirrors body_metric_history: one row per (user, metric) with
    the current target value. Goals are upserted by the save_body_goal service.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_metric_goals (
            user_id TEXT NOT NULL,
            metric TEXT NOT NULL,
            target_value REAL NOT NULL,
            updated_at TEXT NOT NULL,
            source TEXT,
            PRIMARY KEY(user_id, metric),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (15, now),
    )


def _apply_v16(conn: sqlite3.Connection) -> None:
    """Add per-set RPE (rating of perceived exertion) to set_logs.

    Optional ``rpe REAL`` column, 1-10 in 0.5 steps (Zourdos 2016 RIR-based
    scale: 10 = 0 reps in reserve, 9 = 1, 8 = 2, ...). Nullable, so existing
    rows and cardio/legacy sets are unaffected (stay NULL). This is the
    subjective "how hard was that" axis (Datenlage/Kraft coaching).
    """
    # Guard like v12: migration tests use partial DB fixtures that may not have
    # the set_logs table; only alter it when present.
    _table_exists_sql = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='set_logs'"
    if conn.execute(_table_exists_sql).fetchone() is not None:
        if not _column_exists(conn, "set_logs", "rpe"):
            conn.execute("ALTER TABLE set_logs ADD COLUMN rpe REAL")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (16, now),
    )


def _apply_v17(conn: sqlite3.Connection) -> None:
    """Add per-user strength goals (target weight x target reps, one row per exercise).

    Long format mirrors body_metric_goals: one row per (user, exercise) with the
    current strength target. Goals are upserted by the save_strength_goal
    service. Target design (Lucas, 20.12.2026): Gewicht x Wiederholungen.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS strength_goals (
            user_id TEXT NOT NULL,
            exercise_id TEXT NOT NULL,
            target_weight REAL NOT NULL,
            target_reps INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            source TEXT,
            PRIMARY KEY(user_id, exercise_id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (17, now),
    )


def _apply_v18(conn: sqlite3.Connection) -> None:
    """Add per-user strength profiles (sex, birth year) for Phase 3a auto-goals.

    One row per user (user_id PK). The profile feeds standards.classify_strength:
    sex + birth year -> JSAMS/UN age band -> scientific norm deciles -> 5-level
    strength classification + conservative auto-goals (Lucas, 21.12.2026:
    no manual strength goals for the big three — the system derives them).
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id TEXT NOT NULL PRIMARY KEY,
            sex TEXT NOT NULL,
            birth_year INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            source TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (18, now),
    )


def _apply_v13(conn: sqlite3.Connection) -> None:
    """Add M:N link table exercise_equipment (exercise <-> equipment).

    Exercises stay slim movement patterns ("Schulterdrücken"); equipment is a
    separate dimension linked M:N — same pattern as exercise_muscle_groups.
    The legacy single ``exercises.equipment_id`` column is kept as a primary
    mirror (first link) for backwards compatibility; the link table is the
    source of truth. Existing single assignments are backfilled as links.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS exercise_equipment (
            exercise_id TEXT NOT NULL,
            equipment_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (exercise_id, equipment_id)
        );
        CREATE INDEX IF NOT EXISTS idx_exercise_equipment_equipment_id
            ON exercise_equipment(equipment_id);
        """
    )

    # Backfill: every exercise with a legacy equipment_id gets exactly one link.
    # Guarded like v12 so partial-DB fixtures (missing exercises/equipment_id)
    # migrate without errors.
    _table_exists_sql = (
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exercises'"
    )
    if conn.execute(_table_exists_sql).fetchone() is not None:
        if _column_exists(conn, "exercises", "equipment_id"):
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT OR IGNORE INTO exercise_equipment(exercise_id, equipment_id, created_at)
                SELECT id, TRIM(equipment_id), ?
                FROM exercises
                WHERE equipment_id IS NOT NULL AND TRIM(equipment_id) != ''
                """,
                (now,),
            )

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (13, now),
    )


def _apply_v19(conn: sqlite3.Connection) -> None:
    """Add per-set quality fields to set_logs (H2, 22.12.2026).

    Optional columns, all nullable so existing rows stay untouched:
    rest_seconds (pause to previous set), tempo ("3-1-2-0"-style string),
    rir (reps in reserve, 0-6 in 0.5 steps), set_type
    (warmup/working/top/drop/failure, default working at write time),
    quality_note (free text). Warmup sets store volume=0 (see coordinator).
    """
    _table_exists_sql = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='set_logs'"
    if conn.execute(_table_exists_sql).fetchone() is not None:
        for column, coltype in (
            ("rest_seconds", "REAL"),
            ("tempo", "TEXT"),
            ("rir", "REAL"),
            ("set_type", "TEXT"),
            ("quality_note", "TEXT"),
        ):
            if not _column_exists(conn, "set_logs", column):
                conn.execute(f"ALTER TABLE set_logs ADD COLUMN {column} {coltype}")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
        (19, now),
    )
