"""Tests for P0#5 (implicit session grouping) and P0#6 (doppel_zaehlen per exercise).

Covers:
- HAFitnessStore._get_latest_workout_id_for_user_since: floor filtering, user isolation
- HAFitnessStore._touch_workout: moves ended_at/finished_at/updated_at forward
- Coordinator.save_set implicit path: sets within the session window join the
  user's latest workout (touch + incrementing set numbers), expired window starts
  a new workout
- Coordinator.exercise_double_count: per-exercise flag OR session-wide override
- Coordinator._persist_set volume: weight * reps * 2 when doppel_zaehlen applies
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness import storage as _storage_mod
from custom_components.ha_fitness.const import METRIC_TYPE_STRENGTH


def _utc(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# storage level (real SQLite)
# ---------------------------------------------------------------------------

def _make_store(tmp_path: Path) -> _storage_mod.HAFitnessStore:
    hass = MagicMock()
    hass.config.path = MagicMock(return_value=str(tmp_path / "ha_fitness.db"))
    store = _storage_mod.HAFitnessStore(hass)
    store._initialize()
    return store


class TestLatestWorkoutIdForUserSince:
    def test_floor_excludes_older_workout(self, tmp_path):
        store = _make_store(tmp_path)
        t0 = _utc(2026, 12, 15, 10, 0)
        workout_id = store._start_workout("u1", t0)
        store._finish_workout(workout_id, t0 + timedelta(minutes=30))

        # Floor 60 min after the workout ended -> outside the window.
        assert store._get_latest_workout_id_for_user_since("u1", _storage_mod._isoformat(t0 + timedelta(minutes=90))) is None
        # Floor 10 min before the workout ended -> inside the window.
        assert store._get_latest_workout_id_for_user_since("u1", _storage_mod._isoformat(t0 + timedelta(minutes=20))) == workout_id

    def test_user_isolation(self, tmp_path):
        store = _make_store(tmp_path)
        t0 = _utc(2026, 12, 15, 10, 0)
        workout_id = store._start_workout("u1", t0)
        store._finish_workout(workout_id, t0)

        assert store._get_latest_workout_id_for_user_since("u2", _storage_mod._isoformat(t0 - timedelta(hours=1))) is None
        assert store._get_latest_workout_id_for_user_since("u1", _storage_mod._isoformat(t0 - timedelta(hours=1))) == workout_id

    def test_returns_most_recent_when_multiple(self, tmp_path):
        store = _make_store(tmp_path)
        t0 = _utc(2026, 12, 15, 10, 0)
        first = store._start_workout("u1", t0)
        store._finish_workout(first, t0 + timedelta(minutes=10))
        second = store._start_workout("u1", t0 + timedelta(hours=1))
        store._finish_workout(second, t0 + timedelta(hours=1, minutes=30))

        # Floor between both workouts -> only the second qualifies.
        assert store._get_latest_workout_id_for_user_since("u1", _storage_mod._isoformat(t0 + timedelta(minutes=30))) == second

    def test_open_workout_matches_via_started_at(self, tmp_path):
        store = _make_store(tmp_path)
        t0 = _utc(2026, 12, 15, 10, 0)
        workout_id = store._start_workout("u1", t0)  # never finished

        assert store._get_latest_workout_id_for_user_since("u1", _storage_mod._isoformat(t0 - timedelta(minutes=5))) == workout_id
        assert store._get_latest_workout_id_for_user_since("u1", _storage_mod._isoformat(t0 + timedelta(minutes=5))) is None


class TestTouchWorkout:
    def test_touch_moves_end_timestamps(self, tmp_path):
        store = _make_store(tmp_path)
        t0 = _utc(2026, 12, 15, 10, 0)
        workout_id = store._start_workout("u1", t0)
        store._finish_workout(workout_id, t0 + timedelta(minutes=10))

        later = t0 + timedelta(minutes=40)
        store._touch_workout(workout_id, _storage_mod._isoformat(later))

        import sqlite3

        conn = sqlite3.connect(store._db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT ended_at, finished_at, updated_at, status FROM workouts WHERE id = ?", (workout_id,)).fetchone()
        conn.close()
        assert row["ended_at"] == _storage_mod._isoformat(later)
        assert row["finished_at"] == _storage_mod._isoformat(later)
        assert row["updated_at"] == _storage_mod._isoformat(later)
        assert row["status"] == "completed"


# ---------------------------------------------------------------------------
# coordinator level (mocked store)
# ---------------------------------------------------------------------------

def _window_coordinator():
    """Coordinator + stateful store mock for implicit save_set paths."""
    state = {"workout_id": None, "set_count": 0}
    persist_calls: list[dict] = []

    store = MagicMock()
    store.async_get_current_open_workout = AsyncMock(return_value=None)
    store.async_get_latest_set_for_exercise = AsyncMock(return_value=None)

    async def lookup(user_id, floor):
        return state["workout_id"]

    store.async_get_latest_workout_id_for_user_since = AsyncMock(side_effect=lookup)

    async def start(user_id, ts):
        state["workout_id"] = 42
        state["set_count"] = 0
        return 42

    store.async_start_workout = AsyncMock(side_effect=start)
    store.async_finish_workout = AsyncMock()
    store.async_touch_workout = AsyncMock()

    async def count(workout_id):
        return state["set_count"]

    store.async_get_set_count_for_workout = AsyncMock(side_effect=count)

    async def persist(**kwargs):
        persist_calls.append(kwargs)
        state["set_count"] += 1

    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {"bicep_curl": {"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 0}}
    coord._exercises = []
    coord._equipment_by_id = {}
    coord._doppel_zaehlen = False
    coord._locale = "de"
    coord._active_equipment_id = None
    coord._workout_state = "ready"
    coord._current_workout_id = None
    coord._current_workout_user_id = None
    coord._current_set_number = 0
    coord._listeners = []
    coord.hass = MagicMock()
    coord._store = store
    coord.resolve_user_id = AsyncMock(return_value="u1")
    coord._persist_set = AsyncMock(side_effect=persist)
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    return coord, store, state, persist_calls


class TestImplicitSessionGrouping:
    @pytest.mark.asyncio
    async def test_first_implicit_set_starts_and_finishes_workout(self):
        coord, store, state, persist_calls = _window_coordinator()
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)

        store.async_start_workout.assert_awaited_once()
        store.async_finish_workout.assert_awaited_once()
        store.async_touch_workout.assert_not_awaited()
        assert persist_calls[0]["workout_id"] == 42
        assert persist_calls[0]["set_number"] == 1

    @pytest.mark.asyncio
    async def test_second_implicit_set_joins_latest_workout(self):
        coord, store, state, persist_calls = _window_coordinator()
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)
        await coord.save_set(exercise="bicep_curl", weight=12, reps=8)

        store.async_start_workout.assert_awaited_once()
        store.async_finish_workout.assert_awaited_once()
        store.async_touch_workout.assert_awaited_once()
        assert [call["set_number"] for call in persist_calls] == [1, 2]
        assert {call["workout_id"] for call in persist_calls} == {42}

    @pytest.mark.asyncio
    async def test_expired_window_starts_new_workout(self):
        coord, store, state, persist_calls = _window_coordinator()
        # Simulate window expiry: lookup always returns None.
        store.async_get_latest_workout_id_for_user_since = AsyncMock(return_value=None)
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)

        assert store.async_start_workout.await_count == 2
        assert store.async_finish_workout.await_count == 2
        store.async_touch_workout.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_lookup_floor_is_window_before_now(self):
        coord, store, state, persist_calls = _window_coordinator()
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)

        call_args = store.async_get_latest_workout_id_for_user_since.await_args
        floor = call_args.args[1]
        started_at = store.async_start_workout.await_args.args[1]
        delta = started_at - floor
        assert delta == timedelta(minutes=_coord_mod._IMPLICIT_SESSION_WINDOW_MINUTES)


# ---------------------------------------------------------------------------
# P0#6: doppel_zaehlen (weight per hand -> volume x2)
# ---------------------------------------------------------------------------

def _volume_coordinator(exercise_row: dict, session_flag: bool = False):
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {"bicep_curl": exercise_row}
    coord._exercises = [exercise_row]
    coord._equipment_by_id = {}
    coord._doppel_zaehlen = session_flag
    coord._locale = "de"
    coord._active_equipment_id = None
    coord._workout_state = "ready"
    coord._current_workout_id = None
    coord._current_workout_user_id = None
    coord._current_set_number = 0
    coord._listeners = []
    coord.hass = MagicMock()
    store = MagicMock()
    store.async_save_set = AsyncMock(return_value=1)
    store.async_get_current_open_workout = AsyncMock(return_value=None)
    store.async_get_latest_set_for_exercise = AsyncMock(return_value=None)
    store.async_get_latest_workout_id_for_user_since = AsyncMock(return_value=None)
    store.async_start_workout = AsyncMock(return_value=9)
    store.async_finish_workout = AsyncMock()
    store.async_touch_workout = AsyncMock()
    store.async_get_set_count_for_workout = AsyncMock(return_value=0)
    coord._store = store
    coord.resolve_user_id = AsyncMock(return_value="u1")
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    return coord, store


class TestExerciseDoubleCount:
    def test_session_flag_doubles_any_exercise(self):
        coord, _ = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 0})
        coord.set_doppel_zaehlen(True)
        assert coord.exercise_double_count("bicep_curl") is True
        assert coord.exercise_double_count(None) is True

    def test_exercise_flag_doubles_without_session_flag(self):
        coord, _ = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 1})
        assert coord.exercise_double_count("bicep_curl") is True

    def test_no_flag_counts_once(self):
        coord, _ = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 0})
        assert coord.exercise_double_count("bicep_curl") is False
        assert coord.exercise_double_count(None) is False

    def test_unknown_exercise_falls_back_to_session_flag(self):
        coord, _ = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 0})
        assert coord.exercise_double_count("gibt_es_nicht") is False
        coord.set_doppel_zaehlen(True)
        assert coord.exercise_double_count("gibt_es_nicht") is True


class TestVolumeDoubledForFlaggedExercise:
    @pytest.mark.asyncio
    async def test_flagged_exercise_doubles_volume(self):
        coord, store = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 1})
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)

        kwargs = store.async_save_set.await_args.kwargs
        assert kwargs["volume"] == 100  # 10 kg x 5 reps x 2 (per hand)
        assert kwargs["weight"] == 10

    @pytest.mark.asyncio
    async def test_unflagged_exercise_counts_once(self):
        coord, store = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 0})
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)

        kwargs = store.async_save_set.await_args.kwargs
        assert kwargs["volume"] == 50

    @pytest.mark.asyncio
    async def test_session_flag_overrides_unflagged_exercise(self):
        coord, store = _volume_coordinator({"metric_type": METRIC_TYPE_STRENGTH, "doppel_zaehlen": 0})
        coord.set_doppel_zaehlen(True)
        await coord.save_set(exercise="bicep_curl", weight=10, reps=5)

        kwargs = store.async_save_set.await_args.kwargs
        assert kwargs["volume"] == 100
