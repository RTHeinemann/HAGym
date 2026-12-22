"""H2 (22.12.2026): Satz-Qualitaet — Schema v19.

Pins:
- normalize_rir: 0-6, 0.5 steps, clamp; None/ungueltig -> None.
- normalize_set_type: case-insensitive, unbekannt -> None.
- Migration: apply_migrations auf frischer DB -> Version 19, set_logs hat
  die 5 neuen Spalten, idempotent.
- Storage: _save_set speichert rest_seconds/tempo/rir/set_type/quality_note
  und _get_recent_sets gibt sie zurueck.
- _update_set: quality fields + volume-Umrechnung bei set_type=working
  (warmup -> 0.0, working -> weight*reps).
"""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import migrations as _migrations
from custom_components.ha_fitness import storage as _storage_mod
from custom_components.ha_fitness.strength import normalize_rir, normalize_set_type


def test_normalize_rir():
    assert normalize_rir(0) == 0
    assert normalize_rir(3.5) == 3.5
    assert normalize_rir(6) == 6
    assert normalize_rir(9) == 6  # clamp
    assert normalize_rir(2.3) == 2.5  # snap to 0.5
    assert normalize_rir(None) is None
    assert normalize_rir("x") is None
    assert normalize_rir(-1) is None


def test_normalize_set_type():
    assert normalize_set_type("warmup") == "warmup"
    assert normalize_set_type(" WARMUP ") == "warmup"
    assert normalize_set_type("Drop") == "drop"
    assert normalize_set_type("bogus") is None
    assert normalize_set_type(None) is None
    assert normalize_set_type(3) is None


def test_migration_v19_columns_and_version():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _migrations.apply_migrations(conn)
    version = conn.execute(
        "SELECT MAX(version) FROM schema_migrations"
    ).fetchone()[0]
    assert version == 19
    cols = {
        r[1] for r in conn.execute("PRAGMA table_info(set_logs)").fetchall()
    }
    assert {"rest_seconds", "tempo", "rir", "set_type", "quality_note"} <= cols
    # Idempotent: second run must not error or duplicate.
    _migrations.apply_migrations(conn)
    assert conn.execute(
        "SELECT MAX(version) FROM schema_migrations"
    ).fetchone()[0] == 19


@pytest.fixture()
def store(tmp_path):
    class _FakeConfig:
        def path(self, *parts):
            joined = os.path.join(str(tmp_path), *parts)
            os.makedirs(os.path.dirname(joined), exist_ok=True)
            return joined

    fake_hass = SimpleNamespace(config=_FakeConfig())
    store = _storage_mod.HAFitnessStore(fake_hass)
    store._initialize()
    yield store


def _dt(day=1, hour=12):
    return datetime(2026, 12, day, hour, 0, 0, tzinfo=timezone.utc)


def test_save_set_stores_quality_fields(store):
    set_id = store._save_set(
        "u1", None, "Bizepscurls", "bicep_curl", None,
        40.0, 12, 480.0, None, _dt(),
        rest_seconds=90.0, tempo="3-1-2-0", rir=2.0,
        set_type="working", quality_note="Knie stabil",
    )
    row = store._get_recent_sets(5, "u1")[0]
    assert row["id"] == set_id
    assert row["rest_seconds"] == 90.0
    assert row["tempo"] == "3-1-2-0"
    assert row["rir"] == 2.0
    assert row["set_type"] == "working"
    assert row["quality_note"] == "Knie stabil"


def test_save_set_without_quality_fields_stays_null(store):
    store._save_set("u1", None, "Bankdrücken", "bench_press", None,
                    80.0, 10, 800.0, None, _dt())
    row = store._get_recent_sets(5, "u1")[0]
    assert row["set_type"] is None
    assert row["rir"] is None
    assert row["rest_seconds"] is None


def test_update_set_quality_fields_and_volume(store):
    set_id = store._save_set(
        "u1", None, "Bankdrücken", "bench_press", None,
        80.0, 10, 800.0, None, _dt(),
    )
    updated = store._update_set(
        set_id, None, None, None, None, None, None,
        rest_seconds=150.0, tempo="2-0-1-0", rir=1.0,
        set_type="warmup", quality_note="Aufwärmen",
    )
    assert updated["set_type"] == "warmup"
    assert updated["rir"] == 1.0
    assert updated["rest_seconds"] == 150.0
    assert updated["volume"] == 0.0  # warmup -> volume excluded

    updated = store._update_set(
        set_id, None, None, 90.0, 5, None, None,
        set_type="working",
    )
    assert updated["set_type"] == "working"
    assert updated["volume"] == 450.0
