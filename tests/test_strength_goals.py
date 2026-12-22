"""Tests for per-user strength goals — migration v17 + storage + coordinator + sensor + service schema.

Covers:
- Migration v17 creates strength_goals and bumps schema_migrations to 17
- Migration is idempotent (safe on already-migrated DBs)
- _set_strength_goal upserts one row per (user, exercise): overwrite, never duplicate
- _set_strength_goal auto-creates the users row
- _get_strength_goals returns {exercise_id: {target_weight, target_reps}} and isolates users
- Goals never touch the set history (set_logs)
- Coordinator.async_save_strength_goal: persists, caches, notifies listeners + adder,
  rejects unknown exercise / invalid weight / invalid reps (ValueError)
- HAFitnessStrengthGoalSensor: unique_id, native_value, discovery attributes
- The REGISTERED service schema for save_strength_goal (the real validation!):
  required fields, coercion, rejection of missing fields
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

import importlib

# "from ... import __init__" greift das Attribut, nicht das Modul —
# importlib holtzuverlässig das Paket-Modul selbst.
_pkg_mod = importlib.import_module("custom_components.ha_fitness")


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


def _strength_coordinator() -> "_coord_mod.HAFitnessCoordinator":
    """Coordinator instance without __init__ (pattern from test_body_goals)."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    # Phase 3c: State-Attribute fuer _refresh_user_statistics (Partial-Instanz ohne __init__)
    coord._muscle_groups = []
    coord._muscle_group_by_id = {}
    coord._exercise_muscle_group_map_by_exercise = {}
    coord._user_strength_goals = {}
    coord._user_profiles = {}
    coord._exercise_metric_stats_per_user = {}
    coord._user_statistics = {}  # Phase 2c: get_user_projections liest diesen Cache
    coord._user_bodyweights = {}  # Phase 2c: _refresh_user_statistics liest dies
    coord._strength_goal_entity_adder = None
    coord._listeners = []
    coord._users = [{"id": "u1", "display_name": "Lucas"}]
    coord._store = MagicMock()
    coord._store.async_set_strength_goal = AsyncMock()
    # Phase 2c: async_save_strength_goal triggert _refresh_user_statistics —
    # die Stats-Store-Methoden brauchen return-Werte (wie test_coaching_engine).
    coord._store.async_get_total_volume = AsyncMock(return_value=0.0)
    coord._store.async_get_set_count = AsyncMock(return_value=0)
    coord._store.async_get_workout_count = AsyncMock(return_value=0)
    coord._store.async_get_weekly_summary = AsyncMock(return_value={})
    coord._store.async_get_user_training_pattern = AsyncMock(return_value={})
    coord._store.async_get_user_sets_since = AsyncMock(return_value=[])
    coord._store.async_get_user_sets = AsyncMock(return_value=[])
    coord.resolve_user_id = AsyncMock(return_value="u1")
    coord._notify_listeners = MagicMock()
    coord._exercise_by_id = {
        "bench_press": {"name_de": "Bankdrücken", "name_en": "Bench Press"},
        "squat": {"name_de": "Kniebeugen", "name_en": "Squat"},
    }
    coord._locale = "de"
    coord.display_name = "HAGym"
    coord.hass = MagicMock()
    coord.hass.config.time_zone = "Europe/Berlin"
    return coord


class TestMigrationV17:
    def test_creates_table_and_version(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "strength_goals" in tables
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 19
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(strength_goals)")
        }
        assert {"user_id", "exercise_id", "target_weight", "target_reps", "updated_at", "source"} <= cols

    def test_idempotent(self, tmp_path):
        db_path = tmp_path / "ha_fitness.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        _mig_mod.apply_migrations(conn)
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 19
        rows = conn.execute(
            "SELECT COUNT(*) AS c FROM schema_migrations WHERE version=17"
        ).fetchone()["c"]
        assert rows == 1


class TestStrengthGoalStorage:
    def test_set_creates_user_row(self, store):
        store._set_strength_goal("user1", "bench_press", 80.0, 5, "manual")
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE id='user1'"
            ).fetchone()
            assert row["c"] == 1

    def test_upsert_overwrites_not_duplicates(self, store):
        store._set_strength_goal("user1", "bench_press", 70.0, 8)
        store._set_strength_goal("user1", "bench_press", 80.0, 5)
        goals = store._get_strength_goals("user1")
        assert goals == {"bench_press": {"target_weight": 80.0, "target_reps": 5.0}}
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM strength_goals WHERE user_id='user1'"
            ).fetchone()
            assert row["c"] == 1

    def test_multiple_exercises(self, store):
        store._set_strength_goal("user1", "bench_press", 80.0, 5)
        store._set_strength_goal("user1", "squat", 100.0, 5)
        goals = store._get_strength_goals("user1")
        assert goals == {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0},
            "squat": {"target_weight": 100.0, "target_reps": 5.0},
        }

    def test_per_user_isolation(self, store):
        store._set_strength_goal("user1", "bench_press", 80.0, 5)
        store._set_strength_goal("user2", "bench_press", 60.0, 8)
        assert store._get_strength_goals("user1") == {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0}
        }
        assert store._get_strength_goals("user2") == {
            "bench_press": {"target_weight": 60.0, "target_reps": 8.0}
        }
        assert store._get_strength_goals("user3") == {}

    def test_goals_do_not_touch_set_history(self, store):
        # Strength goals must never write into set_logs (history stays clean).
        store._set_strength_goal("user1", "bench_press", 80.0, 5)
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM set_logs WHERE exercise_id='bench_press'"
            ).fetchone()
            assert row["c"] == 0


class TestCoordinatorStrengthGoals:
    @pytest.mark.asyncio
    async def test_save_updates_cache_and_store(self):
        coord = _strength_coordinator()
        user_id = await coord.async_save_strength_goal("bench_press", 80.0, 5)
        assert user_id == "u1"
        assert coord.get_user_strength_goals("u1") == {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0}
        }
        coord._store.async_set_strength_goal.assert_awaited_once_with(
            "u1", "bench_press", 80.0, 5, "manual"
        )
        coord._notify_listeners.assert_called_once()

    @pytest.mark.asyncio
    async def test_save_resolves_exercise_by_name_de(self):
        coord = _strength_coordinator()
        await coord.async_save_strength_goal("Bankdrücken", 80.0, 5)
        assert "bench_press" in coord.get_user_strength_goals("u1")

    @pytest.mark.asyncio
    async def test_strength_goal_adder_notified(self):
        coord = _strength_coordinator()
        adder = AsyncMock()
        coord.set_runtime_strength_goal_entity_adder(adder)
        await coord.async_save_strength_goal("bench_press", 80.0, 5)
        adder.assert_awaited_once_with("u1")

    @pytest.mark.asyncio
    async def test_second_save_overwrites_cache(self):
        coord = _strength_coordinator()
        await coord.async_save_strength_goal("bench_press", 70.0, 8)
        await coord.async_save_strength_goal("bench_press", 80.0, 5)
        assert coord.get_user_strength_goals("u1") == {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0}
        }
        assert coord._store.async_set_strength_goal.await_count == 2

    @pytest.mark.asyncio
    async def test_unknown_exercise_raises(self):
        coord = _strength_coordinator()
        with pytest.raises(ValueError):
            await coord.async_save_strength_goal("gibt_es_nicht", 80.0, 5)

    @pytest.mark.asyncio
    async def test_invalid_weight_raises(self):
        coord = _strength_coordinator()
        with pytest.raises(ValueError):
            await coord.async_save_strength_goal("bench_press", 0, 5)

    @pytest.mark.asyncio
    async def test_invalid_reps_raises(self):
        coord = _strength_coordinator()
        with pytest.raises(ValueError):
            await coord.async_save_strength_goal("bench_press", 80.0, 0)

    def test_get_returns_copy(self):
        coord = _strength_coordinator()
        coord._user_strength_goals["u1"] = {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0}
        }
        goals = coord.get_user_strength_goals("u1")
        goals["bench_press"]["target_weight"] = 99.0
        assert coord.get_user_strength_goals("u1") == {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0}
        }

    def test_unknown_user_has_no_goals(self):
        coord = _strength_coordinator()
        assert coord.get_user_strength_goals("nobody") == {}


class TestStrengthGoalSensor:
    def _make_sensor(self, exercise_id: str = "bench_press"):
        coord = _strength_coordinator()
        coord._user_strength_goals["u1"] = {
            exercise_id: {"target_weight": 80.0, "target_reps": 5.0}
        }
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        return _sensor_mod.HAFitnessStrengthGoalSensor(coord, entry, user, exercise_id)

    def test_unique_id_and_attrs(self):
        sensor = self._make_sensor()
        assert sensor._attr_unique_id == "testentry_user_u1_strength_goal_bench_press"
        attrs = sensor.extra_state_attributes
        assert attrs["user_id"] == "u1"
        assert attrs["user_name"] == "Lucas"
        assert attrs["exercise_id"] == "bench_press"
        assert attrs["exercise_name"] == "Bankdrücken"
        assert attrs["target_weight"] == 80.0
        assert attrs["target_reps"] == 5.0
        assert attrs["is_goal"] is True
        assert attrs["is_strength_goal"] is True

    def test_native_value_is_target_weight(self):
        sensor = self._make_sensor()
        assert sensor.native_value == 80.0

    def test_name_includes_exercise_and_user(self):
        sensor = self._make_sensor()
        assert sensor.name == "Bankdrücken · Lucas"

    def test_builder_only_for_saved_goals(self):
        coord = _strength_coordinator()
        coord._user_strength_goals["u1"] = {
            "bench_press": {"target_weight": 80.0, "target_reps": 5.0}
        }
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        entities = _sensor_mod._build_per_user_strength_goal_entities(
            coord, entry, user
        )
        assert len(entities) == 1
        assert entities[0]._exercise_id == "bench_press"

    def test_builder_empty_without_goals(self):
        coord = _strength_coordinator()
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        entities = _sensor_mod._build_per_user_strength_goal_entities(
            coord, entry, user
        )
        assert entities == []


class TestServiceSchema:
    """The registered schema is the REAL validation (rpe-400 lesson: services.yaml
    is only UI documentation). Capture it from _register_services and test it."""

    @staticmethod
    def _captured_schema():
        registered: dict[str, object] = {}

        class _FakeServices:
            def has_service(self, domain, name):
                return False

            def async_register(self, domain, name, handler, schema=None, **kwargs):
                registered[name] = schema

        fake_hass = SimpleNamespace(services=_FakeServices())
        _pkg_mod._register_services(fake_hass)
        return registered

    def test_service_is_registered(self):
        registered = self._captured_schema()
        assert "save_strength_goal" in registered

    def test_schema_accepts_and_coerces_valid_data(self):
        schema = self._captured_schema()["save_strength_goal"]
        assert schema is not None
        result = schema(
            {
                "exercise": "bench_press",
                "target_weight": "80.5",
                "target_reps": "5",
                "user_id": "e0bb",
                "source": "test",
            }
        )
        assert result["exercise"] == "bench_press"
        assert result["target_weight"] == 80.5
        assert result["target_reps"] == 5
        assert isinstance(result["target_reps"], int)

    def test_schema_rejects_missing_required_fields(self):
        # Achtung: HA nutzt probatio-voluptuous, die Test-Importe das eigenständige
        # voluptuous-Paket — zwei Invalid-Klassen-Hierarchien. Darum den
        # Klassennamen prüfen statt der konkreten Exception-Klasse.
        schema = self._captured_schema()["save_strength_goal"]
        for bad in (
            {"exercise": "bench_press"},
            {"target_weight": 80.0, "target_reps": 5},
            {"exercise": "bench_press", "target_reps": 5},
        ):
            with pytest.raises(Exception) as excinfo:
                schema(bad)
            assert type(excinfo.value).__name__ in ("MultipleInvalid", "Invalid")
