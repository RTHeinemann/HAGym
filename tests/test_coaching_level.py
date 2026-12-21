"""Tests for Phase 1 coaching sensors: RPE storage, e1RM aggregation,
training-pattern (data-quality) aggregation and coordinator wiring.

Covers:
- Migration v16 adds set_logs.rpe (nullable)
- _save_set stores rpe; read paths (_get_recent_sets/_get_last_set/_get_set_log) return it
- _get_exercise_metric_statistics returns estimated_1rm (best Epley; reps=1 = measured 1RM)
- _get_user_training_pattern counts sets/days/span/regularity-CV per user lane
- Coordinator._refresh_user_statistics populates data_quality; get_user_data_quality defaults
"""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness import migrations as _mig_mod
from custom_components.ha_fitness import storage as _storage_mod
from custom_components.ha_fitness import strength as _strength_mod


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


def _dt(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, 0, 0, tzinfo=timezone.utc)


def _save(store, *, user_id="u1", exercise="bench_press", weight=100.0,
          reps=5, day=1, hour=12, rpe=None, metric_type="strength"):
    return store._save_set(
        user_id, None, exercise, exercise, None,
        weight, reps, weight * reps, None, _dt(day, hour),
        metric_type=metric_type, rpe=rpe,
    )


class TestMigrationV16:
    def test_rpe_column_exists(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(set_logs)")}
        assert "rpe" in cols

    def test_idempotent_on_rich_db(self, tmp_path):
        db = str(tmp_path / "rich.db")
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        _mig_mod.apply_migrations(conn)
        _mig_mod.apply_migrations(conn)  # second pass must not raise
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(set_logs)")}
        assert "rpe" in cols
        conn.close()


class TestRpeRoundTrip:
    def test_save_and_read_back(self, store):
        _save(store, rpe=8.5)
        rows = store._get_recent_sets(10, "u1")
        assert len(rows) == 1
        assert rows[0]["rpe"] == 8.5

    def test_rpe_optional_stays_null(self, store):
        _save(store, rpe=None)
        rows = store._get_recent_sets(10, "u1")
        assert rows[0]["rpe"] is None

    def test_last_set_paths_expose_rpe(self, store):
        _save(store, rpe=9.0)
        assert store._get_last_set()["rpe"] == 9.0
        assert store._get_last_set_for_exercise("bench_press")["rpe"] == 9.0


class TestE1rmAggregation:
    def test_epley_best_set_wins(self, store):
        _save(store, weight=100.0, reps=5, day=1)   # Epley: 100*(1+0.0333*5)=116.65
        _save(store, weight=80.0, reps=10, day=2)   # Epley: 80*1.333=106.64
        stats = store._get_exercise_metric_statistics(
            "bench_press", "strength", user_id="u1", user_ids=None
        )
        assert stats["estimated_1rm"] == pytest.approx(100.0 * (1 + 0.0333 * 5))

    def test_single_rep_is_measured_1rm(self, store):
        _save(store, weight=120.0, reps=1, day=1)
        stats = store._get_exercise_metric_statistics(
            "bench_press", "strength", user_id="u1", user_ids=None
        )
        assert stats["estimated_1rm"] == 120.0

    def test_no_sets_returns_none(self, store):
        stats = store._get_exercise_metric_statistics(
            "bench_press", "strength", user_id="u1", user_ids=None
        )
        assert stats["estimated_1rm"] is None

    def test_user_scopes_are_isolated(self, store):
        _save(store, user_id="u1", weight=100.0, reps=5, day=1)
        _save(store, user_id="u2", weight=60.0, reps=5, day=1)
        s1 = store._get_exercise_metric_statistics(
            "bench_press", "strength", user_id="u1", user_ids=None
        )
        s2 = store._get_exercise_metric_statistics(
            "bench_press", "strength", user_id="u2", user_ids=None
        )
        assert s1["estimated_1rm"] == pytest.approx(116.65)
        assert s2["estimated_1rm"] == pytest.approx(60.0 * (1 + 0.0333 * 5))


class TestTrainingPattern:
    def test_empty_user(self, store):
        pattern = store._get_user_training_pattern("nobody")
        assert pattern["total_sets"] == 0
        assert pattern["distinct_days"] == 0
        assert pattern["weeks_span"] == 0.0
        assert pattern["regularity_cv"] is None

    def test_counts_span_and_regular_cv(self, store):
        # 4 sets across 3 regular weeks (gaps 7,7 -> CV 0)
        _save(store, day=1)
        _save(store, day=1, hour=18)
        _save(store, day=8)
        _save(store, day=15)
        pattern = store._get_user_training_pattern("u1")
        assert pattern["total_sets"] == 4
        assert pattern["distinct_days"] == 3
        assert pattern["weeks_span"] == pytest.approx(2.0)  # 14 days / 7
        assert pattern["regularity_cv"] == pytest.approx(0.0)

    def test_irregular_gaps_raise_cv(self, store):
        # gaps: 2 days, then 12 days -> mean 7, pstdev 5 -> CV ~0.714
        _save(store, day=1)
        _save(store, day=3)
        _save(store, day=15)
        pattern = store._get_user_training_pattern("u1")
        assert pattern["regularity_cv"] == pytest.approx(5.0 / 7.0, rel=1e-3)

    def test_lane_isolation(self, store):
        _save(store, user_id="u1", day=1)
        _save(store, user_id="u2", day=5)
        assert store._get_user_training_pattern("u1")["total_sets"] == 1
        assert store._get_user_training_pattern("u2")["total_sets"] == 1
        assert store._get_user_training_pattern("u1")["first_at"].startswith("2026-12-01")


class TestCoordinatorWiring:
    def _make_coord(self, pattern):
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
        coord._store.async_get_user_training_pattern = AsyncMock(return_value=pattern)
        coord._store.async_get_user_sets_since = AsyncMock(return_value=[])
        coord._store.async_get_user_sets = AsyncMock(return_value=[])
        coord._users = [{"id": "u1"}]
        coord._user_statistics = {}
        coord._user_strength_goals = {}
        coord._user_profiles = {}
        coord._exercise_metric_stats_per_user = {}
        coord._user_bodyweights = {}
        coord._exercise_by_id = {}
        coord._locale = "de"
        return coord

    def test_refresh_populates_data_quality_level2(self):
        import asyncio

        coord = self._make_coord(
            {"total_sets": 40, "distinct_days": 10, "weeks_span": 5.0,
             "regularity_cv": 0.5, "first_at": None, "last_at": None}
        )
        asyncio.run(coord._refresh_user_statistics())
        dq = coord._user_statistics["u1"]["data_quality"]
        assert dq["level"] == 2

    def test_refresh_populates_data_quality_level3(self):
        import asyncio

        coord = self._make_coord(
            {"total_sets": 120, "distinct_days": 30, "weeks_span": 13.0,
             "regularity_cv": 0.3, "first_at": None, "last_at": None}
        )
        asyncio.run(coord._refresh_user_statistics())
        dq = coord._user_statistics["u1"]["data_quality"]
        assert dq["level"] == 3

    def test_irregular_client_capped_at_level2(self):
        import asyncio

        coord = self._make_coord(
            {"total_sets": 200, "distinct_days": 40, "weeks_span": 20.0,
             "regularity_cv": 1.5, "first_at": None, "last_at": None}
        )
        asyncio.run(coord._refresh_user_statistics())
        dq = coord._user_statistics["u1"]["data_quality"]
        assert dq["level"] == 2  # regularity cap

    def test_get_user_data_quality_defaults(self):
        coord = _coord_mod.HAFitnessCoordinator.__new__(
            _coord_mod.HAFitnessCoordinator
        )
        # Phase 3c: State-Attribute fuer _refresh_user_statistics (Partial-Instanz ohne __init__)
        coord._muscle_groups = []
        coord._muscle_group_by_id = {}
        coord._exercise_muscle_group_map_by_exercise = {}
        coord._user_statistics = {}
        dq = coord.get_user_data_quality("unknown")
        assert dq["level"] == 1
        assert dq["total_sets"] == 0
