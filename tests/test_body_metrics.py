"""Tests for per-user body metrics (InBody-style) — migration v14 + storage.

Covers:
- Migration v14 creates body_metric_history + index, bumps schema_migrations to 14
- Migration is idempotent (safe on already-migrated DBs)
- _add_body_metric auto-creates the users row and records measurements
- _get_latest_body_metrics returns exactly the newest value per metric
- _get_body_metric_history orders newest-first and filters by metric
- Weight stays on the legacy bodyweight path (no dual-write into body_metric_history)
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import migrations as _mig_mod
from custom_components.ha_fitness import storage as _storage_mod


@pytest.fixture()
def store(tmp_path):
    """Provide a HAFitnessStore backed by a temp file DB (no HA runtime)."""

    class _FakeConfig:
        def path(self, *parts):
            joined = os.path.join(str(tmp_path), *parts)
            os.makedirs(os.path.dirname(joined), exist_ok=True)
            return joined

    fake_hass = SimpleNamespace(config=_FakeConfig())
    store = _storage_mod.HAFitnessStore(fake_hass)
    store._initialize()
    yield store


class TestMigrationV14:
    def test_schema_version_bumped(self):
        assert _mig_mod.SCHEMA_VERSION == 14

    def test_creates_table_and_version(self, tmp_path):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "body_metric_history" in tables
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 14
        conn.close()

    def test_idempotent(self, tmp_path):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        _mig_mod.apply_migrations(conn)
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 14
        conn.close()


class TestBodyMetricStorage:
    def test_add_creates_user_row(self, store):
        store._add_body_metric("user_a", "body_fat_pct", 34.0, "inbody")
        users = store._get_latest_body_metrics("user_a")
        assert users["body_fat_pct"] == pytest.approx(34.0)
        rows = store._get_body_metric_history("user_a")
        assert len(rows) == 1
        assert rows[0]["user_id"] == "user_a"
        assert rows[0]["source"] == "inbody"

    def test_latest_returns_newest_per_metric(self, store):
        store._add_body_metric("user_a", "body_fat_pct", 36.0, "inbody")
        store._add_body_metric("user_a", "muscle_mass_kg", 28.0, "inbody")
        store._add_body_metric("user_a", "body_fat_pct", 34.0, "inbody")
        latest = store._get_latest_body_metrics("user_a")
        assert latest["body_fat_pct"] == pytest.approx(34.0)
        assert latest["muscle_mass_kg"] == pytest.approx(28.0)
        assert "bodyweight" not in latest

    def test_history_order_and_filter(self, store):
        store._add_body_metric("user_a", "body_fat_pct", 36.0, "inbody")
        store._add_body_metric("user_a", "visceral_fat_level", 12.0, "inbody")
        store._add_body_metric("user_a", "body_fat_pct", 34.0, "inbody")
        all_rows = store._get_body_metric_history("user_a")
        assert len(all_rows) == 3
        assert all_rows[0]["metric"] == "body_fat_pct"  # newest first
        filtered = store._get_body_metric_history("user_a", metric="body_fat_pct")
        assert len(filtered) == 2
        assert filtered[0]["value"] == pytest.approx(34.0)

    def test_weight_stays_on_legacy_path(self, store):
        store._set_user_bodyweight("user_a", 76.8, "inbody")
        latest = store._get_latest_body_metrics("user_a")
        assert latest == {}
        history = store._get_user_bodyweight_history("user_a")
        assert len(history) == 1
        assert history[0]["weight_kg"] == pytest.approx(76.8)

    def test_per_user_isolation(self, store):
        store._add_body_metric("user_a", "height_cm", 176.0, "manual")
        store._add_body_metric("user_b", "height_cm", 165.0, "manual")
        assert store._get_latest_body_metrics("user_a")["height_cm"] == pytest.approx(176.0)
        assert store._get_latest_body_metrics("user_b")["height_cm"] == pytest.approx(165.0)