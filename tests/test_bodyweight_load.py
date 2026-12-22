"""Tests for Phase 3a.2 — körpergewicht-Übungen: effektive Last.

Lucas-Convention 21.12.2026: gemeldetes ``weight`` = ZUSATZgewicht
(Weste/Gurt); effektive Last = Nutzer-KG × bodyweight_factor + Zusatzgewicht.
Nur für Übungen mit ``uses_bodyweight``. Ohne bekanntes KG: gemeldetes
Weight unverändert (ehrlich, nicht raten).

Abdeckung:
- push_ups 0.64: weight 0 -> 49.2 bei KG 76.8; weight 10 (Weste) -> 59.2
- pull_ups 1.00: KG + Zusatz
- dips 0.98
- Übung ohne uses_bodyweight: unverändert
- kein Körpergewicht (Cache leer + Store leer): unverändert
- Cache leer, aber Store kennt KG: skaliert (Fallback)
- Faktor-Clamp > 1.0
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness.const import METRIC_TYPE_STRENGTH


def _coord(factor=0.64, uses_bodyweight=True, bw=76.8, store_bw=None):
    """Coordinator-Mock wie test_p0_session_window._window_coordinator."""
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {
        "push_ups": {
            "id": "push_ups",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
            "uses_bodyweight": uses_bodyweight,
            "bodyweight_factor": factor,
        },
        "pull_ups": {
            "id": "pull_ups",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
            "uses_bodyweight": True,
            "bodyweight_factor": 1.0,
        },
        "dips": {
            "id": "dips",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
            "uses_bodyweight": True,
            "bodyweight_factor": 0.98,
        },
        "bicep_curl": {
            "id": "bicep_curl",
            "metric_type": METRIC_TYPE_STRENGTH,
            "doppel_zaehlen": 0,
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
    store.async_get_user = AsyncMock(
        return_value={"bodyweight": store_bw} if store_bw else None
    )
    coord._store = store
    coord.resolve_user_id = AsyncMock(return_value="u1")
    persist_calls: list[dict] = []

    async def persist(**kwargs):
        persist_calls.append(kwargs)

    coord._persist_set = AsyncMock(side_effect=persist)
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    return coord, persist_calls


class TestEffectiveSetWeight:
    @pytest.mark.asyncio
    async def test_pushups_064_scales_from_bodyweight(self):
        coord, calls = _coord()
        await coord.save_set(exercise="push_ups", weight=0, reps=12)
        assert calls[0]["weight"] == pytest.approx(49.2, abs=0.05)

    @pytest.mark.asyncio
    async def test_pushups_added_weight_stacks_on_top(self):
        coord, calls = _coord()
        await coord.save_set(exercise="push_ups", weight=10, reps=12)
        # 76.8*0.64 = 49.152 + 10 = 59.152 -> 59.2 (1 Stelle)
        assert calls[0]["weight"] == pytest.approx(59.2, abs=0.05)

    @pytest.mark.asyncio
    async def test_pullups_factor_one_equals_bodyweight_plus_added(self):
        coord, calls = _coord()
        await coord.save_set(exercise="pull_ups", weight=0, reps=8)
        assert calls[0]["weight"] == pytest.approx(76.8, abs=0.05)
        await coord.save_set(exercise="pull_ups", weight=20, reps=8)
        assert calls[1]["weight"] == pytest.approx(96.8, abs=0.05)

    @pytest.mark.asyncio
    async def test_dips_098(self):
        coord, calls = _coord()
        await coord.save_set(exercise="dips", weight=0, reps=6)
        assert calls[0]["weight"] == pytest.approx(75.3, abs=0.05)

    @pytest.mark.asyncio
    async def test_exercise_without_flag_unchanged(self):
        coord, calls = _coord()
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)
        assert calls[0]["weight"] == 10

    @pytest.mark.asyncio
    async def test_no_bodyweight_anywhere_reports_unchanged(self):
        coord, calls = _coord(bw=None, store_bw=None)
        await coord.save_set(exercise="push_ups", weight=5, reps=5)
        assert calls[0]["weight"] == 5

    @pytest.mark.asyncio
    async def test_cache_empty_but_store_knows_bodyweight(self):
        coord, calls = _coord(bw=None, store_bw=80.0)
        await coord.save_set(exercise="push_ups", weight=0, reps=5)
        assert calls[0]["weight"] == pytest.approx(51.2, abs=0.05)

    @pytest.mark.asyncio
    async def test_factor_clamped_to_one(self):
        coord, calls = _coord(factor=1.5)
        await coord.save_set(exercise="push_ups", weight=0, reps=5)
        assert calls[0]["weight"] == pytest.approx(76.8, abs=0.05)
