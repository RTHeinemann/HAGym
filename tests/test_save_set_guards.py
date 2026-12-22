"""Tests für save_set-Guards (Feature-Audit 21.12.2026).

Lucas-Freigabe 21.12.2026 ("Ja mach das", Punkt 1):
- weight ist nur für uses_bodyweight-Übungen optional (Default 0 -> scaling)
- weight=None bei Nicht-KG-Übung -> ValueError (Strictness bleibt)
- weight=None bei unbekannter Übung -> ValueError
- Cardio-Übungen über save_set -> ValueError (verweist auf save_activity)

Abdeckung:
- weight=None + push_ups (KG 76.8, Faktor 0.64) -> 49.2
- weight=None + pull_ups (Faktor 1.0) -> 76.8
- weight=None + bench_press (nicht KG) -> ValueError
- weight=None + unbekannte Übung -> ValueError
- crosstrainer (cardio) -> ValueError mit "save_activity"
- weight=None + push_ups ohne KG -> 0.0 (ehrlich, nicht skalierbar)
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness.const import (
    METRIC_TYPE_CARDIO,
    METRIC_TYPE_STRENGTH,
)


def _coord(bw=76.8):
    """Coordinator-Mock wie test_bodyweight_load._coord (dieselben Muster)."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {
        "push_ups": {
            "id": "push_ups",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
            "uses_bodyweight": 1,
            "bodyweight_factor": 0.64,
        },
        "pull_ups": {
            "id": "pull_ups",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
            "uses_bodyweight": 1,
            "bodyweight_factor": 1.0,
        },
        "bench_press": {
            "id": "bench_press",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
            "uses_bodyweight": 0,
            "bodyweight_factor": 1.0,
        },
        "crosstrainer": {
            "id": "crosstrainer",
            "metric_type": METRIC_TYPE_CARDIO,
            "doppel_zaehlen": 0,
            "uses_bodyweight": 0,
            "bodyweight_factor": 1.0,
        },
    }
    coord._exercises = list(coord._exercise_by_id.values())
    coord._equipment_by_id = {}
    coord._doppel_zaehlen = False
    coord._locale = "de"
    coord._active_equipment_id = None
    coord._workout_state = "ready"
    coord._current_workout_id = None
    coord._current_workout_user_id = None
    coord._current_set_number = 0
    coord._listeners = []
    coord._user_bodyweights = {"u1": bw} if bw is not None else {}
    coord.hass = MagicMock()
    store = MagicMock()
    store.async_get_current_open_workout = AsyncMock(return_value=None)
    store.async_get_latest_set_for_exercise = AsyncMock(return_value=None)
    store.async_get_latest_workout_id_for_user_since = AsyncMock(return_value=None)
    store.async_start_workout = AsyncMock(return_value=42)
    store.async_finish_workout = AsyncMock()
    store.async_touch_workout = AsyncMock()
    store.async_get_set_count_for_workout = AsyncMock(return_value=0)
    store.async_get_user = AsyncMock(return_value=None)
    coord._store = store
    coord.resolve_user_id = AsyncMock(return_value="u1")
    persist_calls: list[dict] = []

    async def persist(**kwargs):
        persist_calls.append(kwargs)

    coord._persist_set = AsyncMock(side_effect=persist)
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    return coord, persist_calls


class TestWeightOptionalGuards:
    @pytest.mark.asyncio
    async def test_weight_none_bodyweight_exercise_scales_from_bodyweight(self):
        coord, calls = _coord(bw=76.8)
        await coord.save_set(exercise="push_ups", weight=None, reps=12)
        assert len(calls) == 1
        assert calls[0]["weight"] == pytest.approx(49.2)

    @pytest.mark.asyncio
    async def test_weight_none_pullups_factor_one(self):
        coord, calls = _coord(bw=76.8)
        await coord.save_set(exercise="pull_ups", weight=None, reps=8)
        assert len(calls) == 1
        assert calls[0]["weight"] == pytest.approx(76.8)

    @pytest.mark.asyncio
    async def test_weight_none_non_bodyweight_raises(self):
        coord, calls = _coord(bw=76.8)
        with pytest.raises(ValueError, match="weight is required"):
            await coord.save_set(exercise="bench_press", weight=None, reps=10)
        assert calls == []

    @pytest.mark.asyncio
    async def test_weight_none_unknown_exercise_raises(self):
        coord, calls = _coord(bw=76.8)
        with pytest.raises(ValueError, match="weight is required"):
            await coord.save_set(exercise="gibt_es_nicht", weight=None, reps=10)
        assert calls == []

    @pytest.mark.asyncio
    async def test_weight_none_bodyweight_exercise_without_bodyweight_stores_zero(self):
        # Ehrlich statt raten: ohne Known KG kann nicht skaliert werden -> 0.
        coord, calls = _coord(bw=None)
        await coord.save_set(exercise="push_ups", weight=None, reps=12)
        assert len(calls) == 1
        assert calls[0]["weight"] == pytest.approx(0.0)

    @pytest.mark.asyncio
    async def test_explicit_weight_still_works_for_bodyweight(self):
        # Regression: explizites weight (Zusatzgewicht) bleibt wie 3a.2.
        coord, calls = _coord(bw=76.8)
        await coord.save_set(exercise="push_ups", weight=10, reps=8)
        assert len(calls) == 1
        assert calls[0]["weight"] == pytest.approx(59.2)


class TestCardioGuard:
    @pytest.mark.asyncio
    async def test_cardio_via_save_set_raises_with_pointer(self):
        coord, calls = _coord(bw=76.8)
        with pytest.raises(ValueError, match="save_activity"):
            await coord.save_set(exercise="crosstrainer", weight=0, reps=30)
        assert calls == []

    @pytest.mark.asyncio
    async def test_cardio_guard_fires_before_weight_guard(self):
        # Cardio ohne weight -> Cardio-Meldung (klarere Ursache zuerst).
        coord, calls = _coord(bw=76.8)
        with pytest.raises(ValueError, match="cardio"):
            await coord.save_set(exercise="crosstrainer", weight=None, reps=30)
        assert calls == []