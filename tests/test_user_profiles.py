"""Tests for Phase 3a user profiles — migration v18 + storage + coordinator + sensor + service schema.

Covers:
- Migration v18 creates user_profiles and bumps schema_migrations to 18
- Migration is idempotent (safe on already-migrated DBs)
- _set_user_profile upserts one row per user (overwrite, never duplicate)
- _set_user_profile auto-creates the users row
- _get_user_profile / _get_all_user_profiles round-trip + user isolation
- Coordinator.async_set_user_profile: persists, caches, notifies listeners,
  rejects invalid sex / birth_year (ValueError)
- Coordinator.async_refresh_users loads profiles into the cache
- _refresh_user_statistics builds the strength-levels bundle (e1RM path)
- HAFitnessUserStrengthLevelSensor: unique_id, native_value, name, attrs
- The REGISTERED service schema for set_user_profile (the real validation!):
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
# importlib holt zuverlässig das Paket-Modul selbst.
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


def _profile_coordinator() -> "_coord_mod.HAFitnessCoordinator":
    """Coordinator instance without __init__ (pattern from test_strength_goals)."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    # Phase 3c: State-Attribute fuer _refresh_user_statistics (Partial-Instanz ohne __init__)
    coord._muscle_groups = []
    coord._muscle_group_by_id = {}
    coord._exercise_muscle_group_map_by_exercise = {}
    coord._user_strength_goals = {}
    coord._user_profiles = {}
    coord._user_statistics = {}
    coord._user_bodyweights = {}
    coord._user_body_metrics = {}
    coord._user_body_goals = {}
    coord._exercise_metric_stats_per_user = {}
    coord._listeners = []
    coord._selected_user_id = None
    coord._current_user_id = None
    coord._users = [{"id": "u1", "display_name": "Lucas"}]
    coord._store = MagicMock()
    coord._store.async_set_user_profile = AsyncMock()
    coord._store.async_get_user_profile = AsyncMock(return_value=None)
    coord._store.async_get_users = AsyncMock(return_value=[{"id": "u1"}])
    coord._store.async_get_latest_body_metrics = AsyncMock(return_value={})
    coord._store.async_get_body_goals = AsyncMock(return_value={})
    coord._store.async_get_strength_goals = AsyncMock(return_value={})
    # _refresh_user_statistics needs return values from the stats store:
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
        "deadlift": {"name_de": "Kreuzheben", "name_en": "Deadlift"},
    }
    coord._locale = "de"
    coord.display_name = "HAGym"
    coord.hass = MagicMock()
    coord.hass.config.time_zone = "Europe/Berlin"
    return coord


class TestMigrationV18:
    def test_creates_table_and_version(self, tmp_path):
        db_path = os.path.join(str(tmp_path), "mig.db")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        version = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()["v"]
        assert version == 18
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "user_profiles" in tables
        conn.close()

    def test_idempotent(self, tmp_path):
        db_path = os.path.join(str(tmp_path), "mig2.db")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        _mig_mod.apply_migrations(conn)
        versions = [
            row["version"]
            for row in conn.execute(
                "SELECT version FROM schema_migrations WHERE version=18"
            ).fetchall()
        ]
        assert len(versions) == 1
        conn.close()

    def test_schema_version_constant(self):
        assert _mig_mod.SCHEMA_VERSION == 18


class TestStorageProfiles:
    def test_set_creates_user_row(self, store):
        store._set_user_profile("u1", "m", 1992)
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE id='u1'"
            ).fetchone()
            assert row["c"] == 1

    def test_upsert_overwrites_not_duplicates(self, store):
        store._set_user_profile("u1", "m", 1992)
        store._set_user_profile("u1", "f", 1990)
        with store._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM user_profiles WHERE user_id='u1'"
            ).fetchone()
            assert row["c"] == 1
        profile = store._get_user_profile("u1")
        assert profile is not None
        assert profile["sex"] == "f"
        assert profile["birth_year"] == 1990

    def test_get_returns_none_for_unknown_user(self, store):
        assert store._get_user_profile("niemand") is None

    def test_per_user_isolation(self, store):
        store._set_user_profile("u1", "m", 1992)
        store._set_user_profile("u2", "f", 1990)
        assert store._get_user_profile("u1")["sex"] == "m"
        assert store._get_user_profile("u2")["sex"] == "f"

    def test_get_all_profiles(self, store):
        store._set_user_profile("u1", "m", 1992)
        store._set_user_profile("u2", "f", 1990)
        profiles = store._get_all_user_profiles()
        assert set(profiles) == {"u1", "u2"}
        assert profiles["u2"]["birth_year"] == 1990

    def test_birth_year_is_int(self, store):
        store._set_user_profile("u1", "m", "1992")  # string coercion
        profile = store._get_user_profile("u1")
        assert profile is not None
        assert isinstance(profile["birth_year"], int)


class TestCoordinatorProfiles:
    @pytest.mark.asyncio
    async def test_set_updates_cache_and_store(self):
        coord = _profile_coordinator()
        user_id = await coord.async_set_user_profile("m", 1992)
        assert user_id == "u1"
        assert coord._user_profiles["u1"]["sex"] == "m"
        assert coord._user_profiles["u1"]["birth_year"] == 1992
        coord._store.async_set_user_profile.assert_awaited_once_with(
            "u1", "m", 1992, "manual"
        )
        coord._notify_listeners.assert_called_once()

    @pytest.mark.asyncio
    async def test_sex_variants_normalize(self):
        coord = _profile_coordinator()
        await coord.async_set_user_profile("männlich", 1992)
        assert coord._user_profiles["u1"]["sex"] == "m"
        await coord.async_set_user_profile("female", 1990)
        assert coord._user_profiles["u1"]["sex"] == "f"

    @pytest.mark.asyncio
    async def test_invalid_sex_raises(self):
        coord = _profile_coordinator()
        with pytest.raises(ValueError):
            await coord.async_set_user_profile("divers", 1992)

    @pytest.mark.asyncio
    async def test_invalid_birth_year_raises(self):
        coord = _profile_coordinator()
        with pytest.raises(ValueError):
            await coord.async_set_user_profile("m", 1800)  # zu alt
        with pytest.raises(ValueError):
            await coord.async_set_user_profile("m", 3000)  # Zukunft
        with pytest.raises(ValueError):
            await coord.async_set_user_profile("m", "vierzig")  # kein Jahr

    @pytest.mark.asyncio
    async def test_second_set_overwrites_cache(self):
        coord = _profile_coordinator()
        await coord.async_set_user_profile("m", 1992)
        await coord.async_set_user_profile("f", 1990)
        assert coord._user_profiles["u1"]["sex"] == "f"
        assert coord._store.async_set_user_profile.await_count == 2

    @pytest.mark.asyncio
    async def test_refresh_users_loads_profiles(self):
        coord = _profile_coordinator()
        coord._store.async_get_user_profile = AsyncMock(
            return_value={"user_id": "u1", "sex": "m", "birth_year": 1992}
        )
        await coord.async_refresh_users()
        assert coord._user_profiles["u1"]["sex"] == "m"

    @pytest.mark.asyncio
    async def test_refresh_users_clears_missing_profiles(self):
        coord = _profile_coordinator()
        coord._user_profiles["u1"] = {"sex": "m", "birth_year": 1992}
        coord._store.async_get_user_profile = AsyncMock(return_value=None)
        await coord.async_refresh_users()
        assert "u1" not in coord._user_profiles

    @pytest.mark.asyncio
    async def test_profile_triggers_strength_level_bundle(self):
        # e1RM-Quelle + Körpergewicht seeding -> Bundle entsteht sofort
        # (Stale-Cache-Fix: async_set_user_profile ruht
        # _refresh_user_statistics).
        coord = _profile_coordinator()
        coord._exercise_metric_stats_per_user = {
            "u1": {
                "squat": {"estimated_1rm": 100.0},
                "bench_press": {"estimated_1rm": 60.0},
                "deadlift": {"estimated_1rm": 120.0},
            }
        }
        coord._user_bodyweights = {"u1": 76.8}
        await coord.async_set_user_profile("m", 1992)
        levels = coord.get_user_strength_levels("u1")
        assert set(levels) == {"squat", "bench_press", "deadlift"}
        assert levels["squat"]["level"] == 1  # ratio 1.30 < P10 1.75
        assert levels["squat"]["next_goal_weight_kg"] == pytest.approx(
            1.93 * 76.8, abs=0.05
        )

    @pytest.mark.asyncio
    async def test_no_profile_means_empty_levels(self):
        coord = _profile_coordinator()
        coord._exercise_metric_stats_per_user = {
            "u1": {"squat": {"estimated_1rm": 100.0}}
        }
        coord._user_bodyweights = {"u1": 76.8}
        assert coord.get_user_strength_levels("u1") == {}


class TestSensorStrengthLevel:
    def _sensor(self, coord):
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        return _sensor_mod.HAFitnessUserStrengthLevelSensor(
            coord, entry, user, "squat"
        )

    def test_unique_id(self):
        coord = _profile_coordinator()
        sensor = self._sensor(coord)
        assert sensor._attr_unique_id == "testentry_user_u1_strength_level_squat"

    def test_native_value_unknown_without_bundle(self):
        coord = _profile_coordinator()
        sensor = self._sensor(coord)
        assert sensor.native_value is None

    def test_native_value_is_level(self):
        coord = _profile_coordinator()
        coord._user_statistics = {
            "u1": {
                "strength_levels": {
                    "squat": {"level": 3, "level_label": "Fortgeschritten"}
                }
            }
        }
        sensor = self._sensor(coord)
        assert sensor.native_value == 3

    def test_name_includes_pattern_and_user(self):
        coord = _profile_coordinator()
        sensor = self._sensor(coord)
        assert sensor.name == "Stärke-Level Kniebeugen · Lucas"

    def test_attrs_expose_bundle_and_diagnostics(self):
        coord = _profile_coordinator()
        coord._user_statistics = {
            "u1": {
                "strength_levels": {
                    "squat": {
                        "level": 2,
                        "level_label": "Novize",
                        "percentile": 25.0,
                        "next_goal_weight_kg": 148.2,
                        "milestones": [],
                        "caveat": "test",
                    }
                }
            }
        }
        coord._user_profiles = {"u1": {"sex": "m", "birth_year": 1992}}
        sensor = self._sensor(coord)
        attrs = sensor.extra_state_attributes
        assert attrs["level"] == 2
        assert attrs["level_label"] == "Novize"
        assert attrs["next_goal_weight_kg"] == 148.2
        assert attrs["profile_set"] is True
        assert attrs["profile_sex"] == "m"
        assert attrs["is_strength_level"] is True

    def test_attrs_unknown_profile_diagnostics(self):
        coord = _profile_coordinator()
        sensor = self._sensor(coord)
        attrs = sensor.extra_state_attributes
        assert attrs["level"] is None
        assert attrs["profile_set"] is False

    def test_builder_only_enabled_classifiable_patterns(self):
        coord = _profile_coordinator()
        coord._exercises = [
            {"id": "squat", "enabled": 1, "sort_order": 0},
            {"id": "bench_press", "enabled": 1, "sort_order": 1},
            {"id": "deadlift", "enabled": 1, "sort_order": 2},
            {"id": "bicep_curl", "enabled": 1, "sort_order": 3},
            {"id": "squat_variant", "enabled": 1, "sort_order": 4},
        ]
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        entities = _sensor_mod._build_per_user_strength_level_entities(
            coord, entry, user
        )
        assert len(entities) == 3
        assert {e._pattern for e in entities} == {
            "squat",
            "bench_press",
            "deadlift",
        }

    def test_builder_skips_disabled_patterns(self):
        coord = _profile_coordinator()
        coord._exercises = [
            {"id": "squat", "enabled": 1, "sort_order": 0},
            {"id": "bench_press", "enabled": 0, "sort_order": 1},
            {"id": "deadlift", "enabled": 1, "sort_order": 2},
        ]
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        entities = _sensor_mod._build_per_user_strength_level_entities(
            coord, entry, user
        )
        assert {e._pattern for e in entities} == {"squat", "deadlift"}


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
        assert "set_user_profile" in registered

    def test_schema_accepts_and_coerces_valid_data(self):
        schema = self._captured_schema()["set_user_profile"]
        assert schema is not None
        result = schema(
            {"sex": "m", "birth_year": "1992", "user_id": "e0bb", "source": "test"}
        )
        assert result["sex"] == "m"
        assert result["birth_year"] == 1992
        assert isinstance(result["birth_year"], int)
        assert result["user_id"] == "e0bb"

    def test_schema_rejects_missing_required_fields(self):
        # Achtung: HA nutzt probatio-voluptuous, die Test-Importe das
        # eigenständige voluptuous-Paket — zwei Invalid-Klassen-Hierarchien.
        # Darum den Klassennamen prüfen statt der konkreten Exception-Klasse.
        schema = self._captured_schema()["set_user_profile"]
        for bad in (
            {"sex": "m"},
            {"birth_year": 1992},
            {},
        ):
            with pytest.raises(Exception) as excinfo:
                schema(bad)
            assert type(excinfo.value).__name__ in ("MultipleInvalid", "Invalid")
