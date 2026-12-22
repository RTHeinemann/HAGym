"""Tests for P0#1 (runtime entity rebuild on add/update_exercise) and P0#3 (equipment override on save_set).

Covers:
- Coordinator.equipment_id_from_input: resolves catalog id / name_de / name_en, unknown -> None
- Coordinator.save_set(equipment=...): explicit override wins in all three persist paths,
  unknown reference falls back to default resolution (override=None) + warning
- Coordinator._notify_entity_adder: no-op when unset, swallows adder exceptions
- Coordinator.async_add_exercise / async_update_exercise: trigger the runtime entity adder
- sensor.async_setup_entry: registers the runtime adder; calling it adds entities without reload
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness import sensor as _sensor_mod
from custom_components.ha_fitness.const import (
    DOMAIN,
    METRIC_TYPE_STRENGTH,
    STATE_ACTIVE,
)


EQUIPMENT_CATALOG = {
    "szstange": {"name_de": "SZ-Stange", "name_en": "Barbell", "name": "SZ-Stange"},
    "cable_tower": {"name_de": "Kabelzug", "name_en": "Cable Tower", "name": "Kabelzug"},
    "dumbbell_area": {"name_de": "Kurzhanteln", "name_en": "Dumbbells", "name": "Kurzhanteln"},
}


def _make_coordinator(**overrides) -> "_coord_mod.HAFitnessCoordinator":
    """Coordinator instance without __init__ (pattern from test_person_binding)."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {}
    coord._user_bodyweights = {}
    coord._equipment_by_id = dict(EQUIPMENT_CATALOG)
    coord._entity_adder = None
    coord._listeners = []
    coord.display_name = "HAGym"
    coord.hass = MagicMock()
    for key, value in overrides.items():
        setattr(coord, key, value)
    return coord


# ---------------------------------------------------------------------------
# equipment_id_from_input
# ---------------------------------------------------------------------------

class TestEquipmentIdFromInput:
    def test_empty_returns_none(self):
        coord = _make_coordinator()
        assert coord.equipment_id_from_input(None) is None
        assert coord.equipment_id_from_input("") is None
        assert coord.equipment_id_from_input("   ") is None

    def test_exact_catalog_id(self):
        coord = _make_coordinator()
        assert coord.equipment_id_from_input("szstange") == "szstange"

    def test_display_name_de(self):
        coord = _make_coordinator()
        assert coord.equipment_id_from_input("SZ-Stange") == "szstange"
        assert coord.equipment_id_from_input("sz-stange") == "szstange"

    def test_display_name_en(self):
        coord = _make_coordinator()
        assert coord.equipment_id_from_input("cable tower") == "cable_tower"

    def test_unknown_returns_none(self):
        coord = _make_coordinator()
        assert coord.equipment_id_from_input("GibtEsNicht") is None


# ---------------------------------------------------------------------------
# save_set equipment override (P0#3)
# ---------------------------------------------------------------------------

def _save_set_coordinator(workout_state, store):
    coord = _make_coordinator(
        _workout_state=workout_state,
        _current_workout_id=42 if workout_state == STATE_ACTIVE else None,
        _current_workout_user_id="u1",
        _current_set_number=0,
        _store=store,
    )
    coord.resolve_user_id = AsyncMock(return_value="u1")
    store.async_get_latest_set_for_exercise = AsyncMock(return_value=None)
    coord.exercise_id_from_input = MagicMock(return_value="bicep_curl")
    coord.exercise_display_name = MagicMock(return_value="Bizepscurl")
    coord._validate_set_inputs = MagicMock(return_value=[])
    coord._persist_set = AsyncMock()
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    return coord


class TestSaveSetEquipmentOverride:
    @pytest.mark.asyncio
    async def test_active_workout_path_uses_override(self):
        coord = _save_set_coordinator(STATE_ACTIVE, MagicMock())
        await coord.save_set(
            exercise="Bizepscurl", weight=11.3, reps=12, equipment="SZ-Stange"
        )
        assert coord._persist_set.await_count == 1
        assert coord._persist_set.await_args.kwargs["selected_equipment_id"] == "szstange"

    @pytest.mark.asyncio
    async def test_open_workout_path_uses_override_by_id(self):
        store = MagicMock()
        store.async_get_current_open_workout = AsyncMock(return_value={"id": 7})
        store.async_get_latest_set_for_exercise = AsyncMock(return_value=None)
        store.async_get_set_count_for_workout = AsyncMock(return_value=2)
        coord = _save_set_coordinator("ready", store)
        await coord.save_set(
            exercise="Bizepscurl", weight=11.3, reps=12, equipment="szstange"
        )
        assert coord._persist_set.await_count == 1
        kwargs = coord._persist_set.await_args.kwargs
        assert kwargs["selected_equipment_id"] == "szstange"
        assert kwargs["set_number"] == 3

    @pytest.mark.asyncio
    async def test_new_workout_path_uses_override(self):
        store = MagicMock()
        store.async_get_current_open_workout = AsyncMock(return_value=None)
        store.async_get_latest_set_for_exercise = AsyncMock(return_value=None)
        store.async_start_workout = AsyncMock(return_value=9)
        store.async_finish_workout = AsyncMock()
        store.async_get_latest_workout_id_for_user_since = AsyncMock(return_value=None)
        store.async_touch_workout = AsyncMock()
        coord = _save_set_coordinator("ready", store)
        await coord.save_set(
            exercise="Bizepscurl", weight=11.3, reps=12, equipment="Kabelzug"
        )
        assert coord._persist_set.await_count == 1
        assert coord._persist_set.await_args.kwargs["selected_equipment_id"] == "cable_tower"
        store.async_finish_workout.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_unknown_equipment_falls_back_to_none(self, caplog):
        coord = _save_set_coordinator(STATE_ACTIVE, MagicMock())
        with caplog.at_level(logging.WARNING):
            await coord.save_set(
                exercise="Bizepscurl", weight=11.3, reps=12, equipment="GibtEsNicht"
            )
        assert coord._persist_set.await_count == 1
        assert coord._persist_set.await_args.kwargs["selected_equipment_id"] is None
        assert "GibtEsNicht" in caplog.text

    @pytest.mark.asyncio
    async def test_no_equipment_keeps_default_resolution(self):
        coord = _save_set_coordinator(STATE_ACTIVE, MagicMock())
        await coord.save_set(exercise="Bizepscurl", weight=11.3, reps=12)
        assert coord._persist_set.await_args.kwargs["selected_equipment_id"] is None


# ---------------------------------------------------------------------------
# runtime entity adder plumbing (P0#1)
# ---------------------------------------------------------------------------

class TestNotifyEntityAdder:
    @pytest.mark.asyncio
    async def test_no_adder_is_noop(self):
        coord = _make_coordinator()
        await coord._notify_entity_adder("test_ex")  # must not raise

    @pytest.mark.asyncio
    async def test_adder_called_with_exercise_id(self):
        adder = AsyncMock()
        coord = _make_coordinator()
        coord.set_runtime_entity_adder(adder)
        await coord._notify_entity_adder("test_ex")
        adder.assert_awaited_once_with("test_ex")

    @pytest.mark.asyncio
    async def test_adder_exception_is_swallowed(self, caplog):
        adder = AsyncMock(side_effect=RuntimeError("boom"))
        coord = _make_coordinator()
        coord.set_runtime_entity_adder(adder)
        with caplog.at_level(logging.WARNING):
            await coord._notify_entity_adder("test_ex")  # must not raise
        assert "boom" in caplog.text


class TestAddUpdateExerciseTriggersAdder:
    @pytest.mark.asyncio
    async def test_add_exercise_triggers_adder(self):
        adder = AsyncMock()
        store = MagicMock()
        store.async_add_exercise = AsyncMock()
        coord = _make_coordinator(_store=store)
        coord.set_runtime_entity_adder(adder)
        coord.async_refresh_exercises = AsyncMock()
        coord.async_refresh_statistics = AsyncMock()
        await coord.async_add_exercise(exercise_id="test_ex", name_en="Test Ex")
        adder.assert_awaited_once_with("test_ex")

    @pytest.mark.asyncio
    async def test_update_exercise_triggers_adder_when_changed(self):
        adder = AsyncMock()
        store = MagicMock()
        store.async_update_exercise = AsyncMock(return_value=True)
        coord = _make_coordinator(_store=store)
        coord.set_runtime_entity_adder(adder)
        coord.async_refresh_exercises = AsyncMock()
        coord.async_refresh_statistics = AsyncMock()
        updated = await coord.async_update_exercise(exercise_id="test_ex", name_en="Neu")
        assert updated is True
        adder.assert_awaited_once_with("test_ex")

    @pytest.mark.asyncio
    async def test_update_exercise_no_change_skips_adder(self):
        adder = AsyncMock()
        store = MagicMock()
        store.async_update_exercise = AsyncMock(return_value=False)
        coord = _make_coordinator(_store=store)
        coord.set_runtime_entity_adder(adder)
        updated = await coord.async_update_exercise(exercise_id="test_ex", name_en="Neu")
        assert updated is False
        adder.assert_not_awaited()


# ---------------------------------------------------------------------------
# sensor setup registers a working runtime adder (P0#1, end-to-end)
# ---------------------------------------------------------------------------

class TestSensorSetupRegistersAdder:
    @pytest.mark.asyncio
    async def test_setup_registers_adder_sync_callback(self, monkeypatch):
        """Production path: HA passes a sync callback returning None (no await allowed)."""
        added: list = []

        def sync_collector(entities):
            added.extend(entities)
            return None

        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_exercise_ids",
            property(lambda self: []),
        )
        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_equipment_ids",
            property(lambda self: []),
        )
        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_muscle_group_ids",
            property(lambda self: []),
        )

        coord = _make_coordinator()
        coord.list_persons = AsyncMock(return_value=[])
        coord.exercise_metric_type = MagicMock(return_value=METRIC_TYPE_STRENGTH)
        coord.exercise_display_name = MagicMock(return_value="Test")

        hass = SimpleNamespace(data={DOMAIN: {"entry1": coord}})
        entry = SimpleNamespace(entry_id="entry1")

        await _sensor_mod.async_setup_entry(hass, entry, sync_collector)
        assert coord._entity_adder is not None

        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_exercise_ids",
            property(lambda self: ["test_ex"]),
        )
        await coord._entity_adder("test_ex")
        assert added, "sync callback must receive entities without await errors"

    @pytest.mark.asyncio
    async def test_setup_registers_adder_and_adds_entities(self, monkeypatch):
        added: list = []

        async def collector(entities):
            added.extend(entities)

        # enabled_* are read-only properties on the class -> patch at class level.
        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_exercise_ids",
            property(lambda self: []),
        )
        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_equipment_ids",
            property(lambda self: []),
        )
        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_muscle_group_ids",
            property(lambda self: []),
        )

        coord = _make_coordinator()
        coord.list_persons = AsyncMock(return_value=[])
        coord.exercise_metric_type = MagicMock(return_value=METRIC_TYPE_STRENGTH)
        coord.exercise_display_name = MagicMock(return_value="Test")

        hass = SimpleNamespace(data={DOMAIN: {"entry1": coord}})
        entry = SimpleNamespace(entry_id="entry1")

        await _sensor_mod.async_setup_entry(hass, entry, collector)
        assert coord._entity_adder is not None

        # New exercise appears -> entities are added without any reload.
        monkeypatch.setattr(
            _coord_mod.HAFitnessCoordinator,
            "enabled_exercise_ids",
            property(lambda self: ["test_ex"]),
        )
        await coord._entity_adder("test_ex")
        assert added, "runtime adder must produce entities"
        first_count = len(added)
        assert first_count > 0

        # Duplicate invocation must not double-add.
        await coord._entity_adder("test_ex")
        assert len(added) == first_count


# ---------------------------------------------------------------------------
# P0#4: household scope always includes the active (personal) user
# ---------------------------------------------------------------------------

class TestEffectiveHouseholdUserIds:
    def _coord(self, included, users, selected=None, current=None):
        coord = _make_coordinator()
        coord._included_user_ids = included
        coord._users = users
        coord._selected_user_id = selected
        coord._current_user_id = current
        coord._current_workout_user_id = None
        coord._last_saved_set = None
        return coord

    def test_active_user_included_even_when_config_omits_them(self):
        # The #4 bug: included_user_ids configured WITHOUT the active user ->
        # household silently 0 while personal counts. Helper must add the active user.
        coord = self._coord(
            included=["other_user"],
            users=[{"id": "other_user", "enabled": 1}, {"id": "lucas", "enabled": 1}],
            selected="lucas",
        )
        ids = coord._effective_household_user_ids()
        assert "other_user" in ids
        assert "lucas" in ids

    def test_explicit_scope_still_includes_personal(self):
        coord = self._coord(
            included=None, users=[{"id": "lucas", "enabled": 1}], selected="lucas"
        )
        ids = coord._effective_household_user_ids(explicit=["a"])
        assert "a" in ids
        assert "lucas" in ids

    def test_fallback_all_enabled_users_excludes_disabled(self):
        coord = self._coord(
            included=None,
            users=[
                {"id": "u1", "enabled": 1},
                {"id": "u2", "enabled": 0},
                {"id": "lucas", "enabled": 1},
            ],
            selected="lucas",
        )
        ids = coord._effective_household_user_ids()
        assert "u1" in ids
        assert "lucas" in ids
        assert "u2" not in ids

    def test_legacy_fallback_when_no_users(self):
        from custom_components.ha_fitness.const import LEGACY_USER_ID

        coord = self._coord(included=None, users=[], selected=None, current=None)
        ids = coord._effective_household_user_ids()
        assert ids == [LEGACY_USER_ID]

