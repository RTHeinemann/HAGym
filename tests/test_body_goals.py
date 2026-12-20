"""Tests for per-user body metric goals — migration v15 + storage + coordinator.

Covers:
- Migration v15 creates body_metric_goals and bumps schema_migrations to 15
- Migration is idempotent (safe on already-migrated DBs)
- _set_body_goal upserts one row per (user, metric): overwrite, never duplicate
- _set_body_goal auto-creates the users row
- _get_body_goals returns {metric: target} and isolates users
- Goals never touch the measurement history (body_metric_history)
- Coordinator.async_save_body_goal: persists, caches, notifies listeners + goal adder
- HAFitnessBodyGoalSensor: unique_id, native_value, discovery attributes
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness import migrations as _mig_mod
from custom_components.ha_fitness import sensor as _sensor_mod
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


def _goal_coordinator() -> "_coord_mod.HAFitnessCoordinator":
    """Coordinator instance without __init__ (pattern from test_p0_entity_adder)."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._user_body_goals = {}
    coord._goal_entity_adder = None
    coord._listeners = []
    coord._users = [{"id": "u1", "display_name": "Lucas"}]
    coord._store = MagicMock()
    coord._store.async_set_body_goal = AsyncMock()
    coord.resolve_user_id = AsyncMock(return_value="u1")
    coord._notify_listeners = MagicMock()
    coord.display_name = "HAGym"
    coord.hass = MagicMock()
    return coord


class TestMigrationV15:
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
        assert "body_metric_goals" in tables
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 17
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(body_metric_goals)")
        }
        assert {"user_id", "metric", "target_value", "updated_at", "source"} <= cols

    def test_idempotent(self, tmp_path):
        db_path = tmp_path / "ha_fitness.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        _mig_mod.apply_migrations(conn)
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 17
        rows = conn.execute(
            "SELECT COUNT(*) AS c FROM schema_migrations WHERE version=15"
        ).fetchone()["c"]
        assert rows == 1


class TestBodyGoalStorage:
    def test_set_creates_user_row(self, store):
        store._set_body_goal("user1", "body_fat_pct", 20.0, "manual")
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE id='user1'"
            ).fetchone()
            assert row["c"] == 1

    def test_upsert_overwrites_not_duplicates(self, store):
        store._set_body_goal("user1", "body_fat_pct", 25.0)
        store._set_body_goal("user1", "body_fat_pct", 20.0)
        goals = store._get_body_goals("user1")
        assert goals == {"body_fat_pct": 20.0}
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM body_metric_goals WHERE user_id='user1'"
            ).fetchone()
            assert row["c"] == 1

    def test_multiple_metrics(self, store):
        store._set_body_goal("user1", "bodyweight", 75.0)
        store._set_body_goal("user1", "muscle_mass_kg", 32.0)
        assert store._get_body_goals("user1") == {
            "bodyweight": 75.0,
            "muscle_mass_kg": 32.0,
        }

    def test_per_user_isolation(self, store):
        store._set_body_goal("user1", "body_fat_pct", 20.0)
        store._set_body_goal("user2", "body_fat_pct", 15.0)
        assert store._get_body_goals("user1") == {"body_fat_pct": 20.0}
        assert store._get_body_goals("user2") == {"body_fat_pct": 15.0}
        assert store._get_body_goals("user3") == {}

    def test_goals_do_not_touch_measurements(self, store):
        store._add_body_metric("user1", "body_fat_pct", 30.0)
        store._set_body_goal("user1", "body_fat_pct", 20.0)
        assert store._get_latest_body_metrics("user1") == {"body_fat_pct": 30.0}
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM body_metric_history WHERE user_id='user1'"
            ).fetchone()
            assert row["c"] == 1


class TestCoordinatorGoals:
    @pytest.mark.asyncio
    async def test_save_updates_cache_and_store(self):
        coord = _goal_coordinator()
        user_id = await coord.async_save_body_goal({"body_fat_pct": 20.0})
        assert user_id == "u1"
        assert coord.get_user_body_goals("u1") == {"body_fat_pct": 20.0}
        coord._store.async_set_body_goal.assert_awaited_once_with(
            "u1", "body_fat_pct", 20.0, "manual"
        )
        coord._notify_listeners.assert_called_once()

    @pytest.mark.asyncio
    async def test_goal_adder_notified(self):
        coord = _goal_coordinator()
        adder = AsyncMock()
        coord.set_runtime_goal_entity_adder(adder)
        await coord.async_save_body_goal({"bodyweight": 75.0})
        adder.assert_awaited_once_with("u1")

    @pytest.mark.asyncio
    async def test_second_save_overwrites_cache(self):
        coord = _goal_coordinator()
        await coord.async_save_body_goal({"body_fat_pct": 25.0})
        await coord.async_save_body_goal({"body_fat_pct": 20.0})
        assert coord.get_user_body_goals("u1") == {"body_fat_pct": 20.0}
        assert coord._store.async_set_body_goal.await_count == 2

    def test_get_returns_copy(self):
        coord = _goal_coordinator()
        coord._user_body_goals["u1"] = {"body_fat_pct": 20.0}
        goals = coord.get_user_body_goals("u1")
        goals["body_fat_pct"] = 99.0
        assert coord.get_user_body_goals("u1") == {"body_fat_pct": 20.0}

    def test_unknown_user_has_no_goals(self):
        coord = _goal_coordinator()
        assert coord.get_user_body_goals("nobody") == {}


class TestBodyGoalSensor:
    def _make_sensor(self, metric_key: str):
        coord = _goal_coordinator()
        coord._user_body_goals["u1"] = {"body_fat_pct": 20.0}
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        return _sensor_mod.HAFitnessBodyGoalSensor(coord, entry, user, metric_key)

    def test_unique_id_and_attrs(self):
        sensor = self._make_sensor("body_fat_pct")
        assert sensor._attr_unique_id == "testentry_user_u1_body_goal_body_fat_pct"
        attrs = sensor.extra_state_attributes
        assert attrs["user_id"] == "u1"
        assert attrs["user_name"] == "Lucas"
        assert attrs["metric"] == "body_fat_pct"
        assert attrs["is_goal"] is True

    def test_native_value_from_cache(self):
        sensor = self._make_sensor("body_fat_pct")
        assert sensor.native_value == 20.0

    def test_builder_only_for_saved_goals(self):
        coord = _goal_coordinator()
        coord._user_body_goals["u1"] = {"body_fat_pct": 20.0}
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        entities = _sensor_mod._build_per_user_body_goal_entities(
            coord, entry, user
        )
        assert len(entities) == 1
        assert entities[0]._metric_key == "body_fat_pct"

    def test_builder_empty_without_goals(self):
        coord = _goal_coordinator()
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        entities = _sensor_mod._build_per_user_body_goal_entities(
            coord, entry, user
        )
        assert entities == []