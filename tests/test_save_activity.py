"""Tests für den Cardio-/Aktivitäten-Pfad (save_activity) — Feature-Audit 21.12.2026.

Deckt die bis dahin ungetestete Coordinator-Methode async_save_activity ab
(Audit-Befund: 0 Test-Bezüge):
- unbekannte Übung -> HomeAssistantError
- deaktivierte Übung -> HomeAssistantError
- metric_type=strength wird abgelehnt (verweist auf save_current_set)
- expliziter unsupported metric_type -> HomeAssistantError
- Cardio-Happy-Pfad: impliziter completed Workout, Felder durchgereicht
- explizite user_id gewinnt über Kontext
- offenes Workout wird wiederverwendet (kein implizites)
- explizite workout_id wird validiert
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness.const import (
    METRIC_TYPE_CARDIO,
    METRIC_TYPE_STRENGTH,
)
from homeassistant.exceptions import HomeAssistantError


def _coord():
    """Coordinator-Mock für async_save_activity (Muster wie test_bodyweight_load)."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {
        "crosstrainer": {
            "id": "crosstrainer",
            "metric_type": METRIC_TYPE_CARDIO,
            "enabled": 1,
            "doppel_zaehlen": 0,
        },
        "bench_press": {
            "id": "bench_press",
            "metric_type": METRIC_TYPE_STRENGTH,
            "enabled": 1,
            "doppel_zaehlen": 0,
        },
        "disabled_ex": {
            "id": "disabled_ex",
            "metric_type": METRIC_TYPE_CARDIO,
            "enabled": 0,
            "doppel_zaehlen": 0,
        },
    }
    coord._exercises = list(coord._exercise_by_id.values())
    coord._equipment_by_id = {}
    coord._locale = "de"
    coord._workout_state = "ready"
    coord._current_workout_id = None
    coord._current_workout_user_id = None
    coord._current_set_number = 0
    coord._listeners = []
    coord.hass = MagicMock()
    store = MagicMock()
    store.async_get_current_open_workout = AsyncMock(return_value=None)
    store.async_create_workout = AsyncMock(return_value={"id": 42})
    store.async_save_activity_entry = AsyncMock(return_value=99)
    store.async_get_workout = AsyncMock(return_value=None)
    coord._store = store
    coord.resolve_user_id = AsyncMock(side_effect=lambda uid: f"resolved:{uid}")
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    return coord, store


class TestSaveActivityValidation:
    @pytest.mark.asyncio
    async def test_unknown_exercise_raises(self):
        coord, store = _coord()
        with pytest.raises(HomeAssistantError, match="Unknown exercise_id"):
            await coord.async_save_activity(exercise_id="gibt_es_nicht", user_id="bob")
        store.async_save_activity_entry.assert_not_called()

    @pytest.mark.asyncio
    async def test_disabled_exercise_raises(self):
        coord, store = _coord()
        with pytest.raises(HomeAssistantError, match="disabled"):
            await coord.async_save_activity(exercise_id="disabled_ex", user_id="bob")
        store.async_save_activity_entry.assert_not_called()

    @pytest.mark.asyncio
    async def test_strength_metric_rejected_with_pointer(self):
        coord, store = _coord()
        with pytest.raises(HomeAssistantError, match="save_current_set"):
            await coord.async_save_activity(exercise_id="bench_press", user_id="bob")
        store.async_save_activity_entry.assert_not_called()

    @pytest.mark.asyncio
    async def test_explicit_unsupported_metric_rejected(self):
        coord, store = _coord()
        with pytest.raises(HomeAssistantError, match="Unsupported metric_type"):
            await coord.async_save_activity(
                exercise_id="crosstrainer", metric_type="galactic", user_id="bob"
            )
        store.async_save_activity_entry.assert_not_called()

    @pytest.mark.asyncio
    async def test_explicit_workout_id_validated(self):
        coord, store = _coord()
        store.async_get_workout = AsyncMock(return_value=None)
        with pytest.raises(HomeAssistantError, match="not found"):
            await coord.async_save_activity(
                exercise_id="crosstrainer", workout_id=99, user_id="bob"
            )
        store.async_save_activity_entry.assert_not_called()


class TestSaveActivityHappyPath:
    @pytest.mark.asyncio
    async def test_cardio_implicit_workout_and_field_passthrough(self):
        coord, store = _coord()
        set_id = await coord.async_save_activity(
            exercise_id="crosstrainer",
            user_id="bob",
            distance_m=5000.0,
            duration_seconds=1800,
            calories=400.0,
            intensity="moderat",
            source="polar-bridge",
            notes="Test",
        )
        assert set_id == 99
        # Implizites Workout wurde angelegt und used.
        store.async_create_workout.assert_awaited_once()
        kwargs = store.async_create_workout.call_args.kwargs
        assert kwargs["status"] == "completed"
        assert kwargs["user_id"] == "resolved:bob"
        # Eintrag mit aufgelöstem User + Feldern.
        entry = store.async_save_activity_entry.call_args.kwargs
        assert entry["user_id"] == "resolved:bob"
        assert entry["workout_id"] == 42
        assert entry["metric_type"] == METRIC_TYPE_CARDIO
        assert entry["distance_m"] == 5000.0
        assert entry["duration_seconds"] == 1800
        assert entry["calories"] == 400.0
        assert entry["intensity"] == "moderat"
        assert entry["source"] == "polar-bridge"
        coord._notify_listeners.assert_called_once()
        coord.async_refresh_statistics.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_explicit_user_id_wins_over_context(self):
        coord, store = _coord()
        await coord.async_save_activity(
            exercise_id="crosstrainer", user_id="bob", context_user_id="ctx",
            duration_seconds=60,
        )
        entry = store.async_save_activity_entry.call_args.kwargs
        assert entry["user_id"] == "resolved:bob"

    @pytest.mark.asyncio
    async def test_open_workout_reused_no_implicit(self):
        coord, store = _coord()
        store.async_get_current_open_workout = AsyncMock(return_value={"id": 7})
        await coord.async_save_activity(
            exercise_id="crosstrainer", user_id="bob", duration_seconds=60
        )
        store.async_create_workout.assert_not_called()
        entry = store.async_save_activity_entry.call_args.kwargs
        assert entry["workout_id"] == 7

    @pytest.mark.asyncio
    async def test_created_at_override_used(self):
        coord, store = _coord()
        fixed = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
        await coord.async_save_activity(
            exercise_id="crosstrainer", user_id="bob", duration_seconds=60,
            created_at=fixed,
        )
        entry = store.async_save_activity_entry.call_args.kwargs
        assert entry["created_at"] == fixed