"""Tests for history_funfacts.py — Phase 3a.1 persönliche-Historie-Funfacts.

Covers:
- empty input -> empty bundle (honest)
- single training day -> no since_start_pct (gated), PB fact exists
- two distinct days -> since_start_pct computed (Epley-consistent)
- reps=1 -> measured 1RM (no Epley overshoot)
- negative progress -> negative pct, honest wording
- PB tie-break (same weight, more reps wins)
- exercise name mapping + fallback to raw id
- rows without exercise_id are ignored
- unparseable created_at -> no day bucketing, but PB still works
- user_facts: first day + distinct training-day count
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.history_funfacts import build_history_funfacts


def _row(exercise_id, weight, reps, created_at, rpe=None, metric_type="strength"):
    return {
        "exercise_id": exercise_id,
        "weight": weight,
        "reps": reps,
        "rpe": rpe,
        "metric_type": metric_type,
        "created_at": created_at,
    }


NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)


class TestBuildHistoryFunfacts:
    def test_empty_input_is_empty(self):
        bundle = build_history_funfacts([], now=NOW)
        assert bundle["user_facts"] == []
        assert bundle["by_exercise"] == {}
        assert bundle["generated_at"] == NOW.isoformat()

    def test_single_day_has_pb_but_no_progress(self):
        rows = [
            _row("squat", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("squat", 90.0, 8, "2026-11-15T10:05:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        ex = bundle["by_exercise"]["squat"]
        assert ex["sessions"] == 1
        assert ex["since_start_pct"] is None  # gating: < 2 distinct days
        assert ex["pb"] == {"weight": 100.0, "reps": 5, "day": "2026-11-15"}
        # PB-Fact da, Progressions-Fact nicht.
        assert any("schwerste Serie" in f for f in ex["funfacts"])
        assert not any("seit deinem ersten" in f for f in ex["funfacts"])

    def test_two_days_progress_pct_epley_consistent(self):
        rows = [
            _row("bench_press", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("bench_press", 110.0, 5, "2026-12-01T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        ex = bundle["by_exercise"]["bench_press"]
        assert ex["sessions"] == 2
        assert ex["first_day"] == "2026-11-15"
        assert ex["last_day"] == "2026-12-01"
        # Epley skaliert linear mit dem Gewicht bei gleicher Wdh -> +10 %.
        assert ex["since_start_pct"] == pytest.approx(10.0, abs=1e-6)
        assert any("+10,0 %" in f for f in ex["funfacts"])

    def test_single_rep_is_measured_1rm(self):
        rows = [
            _row("deadlift", 140.0, 1, "2026-11-15T10:00:00+00:00"),
            _row("deadlift", 150.0, 1, "2026-12-01T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        ex = bundle["by_exercise"]["deadlift"]
        assert ex["first_e1rm"] == 140.0
        assert ex["current_e1rm"] == 150.0
        assert ex["since_start_pct"] == pytest.approx((150.0 - 140.0) / 140.0 * 100.0, abs=1e-6)

    def test_negative_progress_is_honest(self):
        rows = [
            _row("squat", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("squat", 80.0, 5, "2026-12-01T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        ex = bundle["by_exercise"]["squat"]
        assert ex["since_start_pct"] == pytest.approx(-20.0, abs=1e-6)
        assert any("unter deinem ersten" in f for f in ex["funfacts"])

    def test_pb_tiebreak_more_reps_wins(self):
        rows = [
            _row("squat", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("squat", 100.0, 8, "2026-11-20T10:00:00+00:00"),
            _row("squat", 100.0, 3, "2026-11-25T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        ex = bundle["by_exercise"]["squat"]
        assert ex["pb"]["reps"] == 8
        assert ex["pb"]["day"] == "2026-11-20"

    def test_exercise_name_mapping_and_fallback(self):
        rows = [
            _row("squat", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("mystery", 50.0, 5, "2026-11-16T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(
            rows, exercise_names={"squat": "Kniebeuge"}, now=NOW
        )
        assert bundle["by_exercise"]["squat"]["exercise_name"] == "Kniebeuge"
        # Unbekannte ID fällt auf die ID zurück.
        assert bundle["by_exercise"]["mystery"]["exercise_name"] == "mystery"

    def test_rows_without_exercise_id_ignored(self):
        rows = [
            _row("", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row(None, 100.0, 5, "2026-11-15T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        assert bundle["by_exercise"] == {}
        assert bundle["user_facts"] == []

    def test_unparseable_created_at_no_day_bucketing(self):
        rows = [
            _row("squat", 100.0, 5, "not-a-date"),
            _row("squat", 120.0, 5, "2026-12-01T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        ex = bundle["by_exercise"]["squat"]
        # Nur der gültige Tag zählt als Session; PB trotzdem aus allen Zeilen.
        assert ex["sessions"] == 1
        assert ex["pb"]["weight"] == 120.0

    def test_user_facts_first_day_and_day_count(self):
        rows = [
            _row("squat", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("bench_press", 60.0, 5, "2026-11-15T11:00:00+00:00"),
            _row("squat", 105.0, 5, "2026-12-01T10:00:00+00:00"),
        ]
        bundle = build_history_funfacts(rows, now=NOW)
        assert len(bundle["user_facts"]) == 1
        fact = bundle["user_facts"][0]
        assert "15.11.2026" in fact
        assert "2 Trainingstage" in fact

    def test_generated_at_without_now(self):
        bundle = build_history_funfacts([], now=None)
        # ISO-Format mit timezone, parses ok.
        datetime.fromisoformat(bundle["generated_at"])


class TestCoordinatorWiringHistoryFunfacts:
    """Coordinator-Wiring: komplette Historie -> Stats-Bundle -> Getter."""

    def _make_coord(self, all_sets):
        from unittest.mock import AsyncMock, MagicMock

        from custom_components.ha_fitness import coordinator as _coord_mod

        coord = _coord_mod.HAFitnessCoordinator.__new__(
            _coord_mod.HAFitnessCoordinator
        )
        # Phase 3c: State-Attribute fuer _refresh_user_statistics (Partial-Instanz ohne __init__)
        coord._muscle_groups = []
        coord._muscle_group_by_id = {}
        coord._exercise_muscle_group_map_by_exercise = {}
        coord.hass = MagicMock()
        coord.hass.config.time_zone = "Europe/Berlin"
        coord._store = MagicMock()
        coord._store.async_get_total_volume = AsyncMock(return_value=0.0)
        coord._store.async_get_set_count = AsyncMock(return_value=0)
        coord._store.async_get_workout_count = AsyncMock(return_value=0)
        coord._store.async_get_weekly_summary = AsyncMock(return_value={})
        coord._store.async_get_user_training_pattern = AsyncMock(
            return_value={
                "total_sets": 0,
                "distinct_days": 0,
                "weeks_span": 0.0,
                "regularity_cv": None,
                "first_at": None,
                "last_at": None,
            }
        )
        coord._store.async_get_user_sets_since = AsyncMock(return_value=[])
        coord._store.async_get_user_sets = AsyncMock(return_value=all_sets)
        coord._users = [{"id": "u1"}]
        coord._user_statistics = {}
        coord._user_strength_goals = {"u1": {}}
        coord._user_profiles = {}
        coord._exercise_metric_stats_per_user = {}
        coord._user_bodyweights = {}
        coord._exercise_by_id = {}
        coord._locale = "de"
        return coord

    def test_refresh_populates_history_funfacts(self):
        import asyncio

        rows = [
            _row("squat", 100.0, 5, "2026-11-15T10:00:00+00:00"),
            _row("squat", 110.0, 5, "2026-12-01T10:00:00+00:00"),
        ]
        coord = self._make_coord(rows)
        asyncio.run(coord._refresh_user_statistics())
        bundle = coord.get_user_history_funfacts("u1")
        assert bundle["generated_at"]
        ex = bundle["by_exercise"]["squat"]
        assert ex["since_start_pct"] == pytest.approx(10.0, abs=1e-6)
        assert coord._user_statistics["u1"]["history_funfacts"] is bundle

    def test_getter_default_for_unknown_user(self):
        coord = self._make_coord([])
        coord._user_statistics = {}
        bundle = coord.get_user_history_funfacts("nobody")
        assert bundle == {"generated_at": None, "user_facts": [], "by_exercise": {}}
