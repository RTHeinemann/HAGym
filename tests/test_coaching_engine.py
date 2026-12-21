"""Phase 2b — Tests für die Coaching-Vorschlags-Engine (coaching.py).

Deckt ab:
- Regel-Engine (Pure Functions): frequency_low, detraining_risk,
  regularity_irregular, consistency_good, volume_low, stagnation,
  goal_gap/goal_achieved, relative_strength_focus, data_thin
- Datenlage-Gating (Level 1 vs 2 vs 3)
- Deterministische Sortierung (warnings zuerst)
- "Kein Raten": fehlende Grundlagen -> keine Suggestion
- Coordinator-Wiring: _refresh_user_statistics bevorratet coaching;
  get_user_coaching/get_user_coaching_suggestions defaults
- Storage: _get_user_sets_since filtert nach user + created_at
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import coaching as _coach_mod
from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness import storage as _storage_mod
from custom_components.ha_fitness import strength as _strength_mod

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _row(days_ago: int, exercise_id: str = "bench_press", weight: float = 100.0,
          reps: int = 5, metric_type: str = "strength") -> dict:
    return {
        "created_at": (NOW - timedelta(days=days_ago)).isoformat(),
        "exercise_id": exercise_id,
        "weight": weight,
        "reps": reps,
        "metric_type": metric_type,
    }


def _ids(suggestions: list[dict]) -> list[str]:
    return [s["id"] for s in suggestions]


def _gen(*, level=2, pattern=None, sets=None, goals=None, bodyweight=None,
         names=None, config=None):
    return _coach_mod.generate_coaching_suggestions(
        level=level,
        pattern=pattern or {},
        recent_sets=sets or [],
        goals=goals or {},
        bodyweight=bodyweight,
        exercise_names=names or {},
        now=NOW,
        config=config,
    )


# --------------------------------------------------------------------------- #
# Datenlage-Gating
# --------------------------------------------------------------------------- #

class TestLevelGating:
    def test_level1_empty_gives_only_data_thin(self):
        out = _gen(level=1)
        assert _ids(out) == ["data_thin"]

    def test_level2_empty_has_no_data_thin(self):
        out = _gen(level=2)
        assert "data_thin" not in _ids(out)

    def test_level1_frequency_is_info_level2_is_warning(self):
        sets = [_row(d) for d in (25, 20, 15, 10, 5, 1)]  # 6 Tage/28 -> unter Ziel
        pat = {"regularity_cv": 0.5, "distinct_days": 6, "total_sets": 6, "weeks_span": 1.0}
        l1 = _gen(level=1, pattern=pat, sets=sets)
        l2 = _gen(level=2, pattern=pat, sets=sets)
        freq1 = [s for s in l1 if s["id"] == "frequency_low"]
        freq2 = [s for s in l2 if s["id"] == "frequency_low"]
        assert freq1 and freq1[0]["severity"] == "info"
        assert freq2 and freq2[0]["severity"] == "warning"

    def test_volume_low_only_from_level2(self):
        sets = [_row(1)] * 3
        pat = {"regularity_cv": 0.5, "distinct_days": 1, "total_sets": 3, "weeks_span": 1.0}
        assert "volume_low" not in _ids(_gen(level=1, pattern=pat, sets=sets))
        assert "volume_low" in _ids(_gen(level=2, pattern=pat, sets=sets))


# --------------------------------------------------------------------------- #
# Einzelne Regeln
# --------------------------------------------------------------------------- #

class TestFrequencyRules:
    def test_frequency_low_fires_below_target(self):
        sets = [_row(d) for d in (27, 21, 14, 7, 2)]  # 5 Tage < 12
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 5})
        freq = [s for s in out if s["id"] == "frequency_low"]
        assert len(freq) == 1
        assert freq[0]["params"]["days_28d"] == 5
        assert freq[0]["params"]["target"] == 3.0

    def test_frequency_low_silent_at_target(self):
        # 12 verschiedene Tage in 28 Tagen = genau 3/Woche -> keine Mängel
        days = [27, 25, 23, 21, 19, 17, 15, 13, 11, 9, 7, 5]
        sets = [_row(d) for d in days]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 12})
        assert "frequency_low" not in _ids(out)

    def test_detraining_risk_fires_after_long_break(self):
        sets = [_row(20), _row(25)]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 2})
        detr = [s for s in out if s["id"] == "detraining_risk"]
        assert len(detr) == 1
        assert detr[0]["params"]["days_since_last"] == pytest.approx(20.0, abs=0.1)

    def test_detraining_risk_silent_when_recent(self):
        sets = [_row(3), _row(8)]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 2})
        assert "detraining_risk" not in _ids(out)

    def test_detraining_fallback_to_pattern_last_at(self):
        # Keine Sets im 56-Tage-Fenster, aber pattern.last_at zeigt 30 Tage her
        pat = {"regularity_cv": None, "distinct_days": 0, "last_at": (NOW - timedelta(days=30)).isoformat()}
        out = _gen(level=2, sets=[], pattern=pat)
        assert "detraining_risk" in _ids(out)

    def test_regularity_irregular_fires_above_threshold(self):
        sets = [_row(d) for d in (25, 18, 9, 2)]
        pat = {"regularity_cv": 1.5, "distinct_days": 10}
        out = _gen(level=2, pattern=pat, sets=sets)
        reg = [s for s in out if s["id"] == "regularity_irregular"]
        assert len(reg) == 1
        assert reg[0]["params"]["threshold"] == 1.0

    def test_regularity_silent_below_threshold_and_few_days(self):
        sets = [_row(1)]
        pat_low_cv = {"regularity_cv": 0.5, "distinct_days": 10}
        pat_few_days = {"regularity_cv": 2.0, "distinct_days": 2}
        assert "regularity_irregular" not in _ids(_gen(level=2, pattern=pat_low_cv, sets=sets))
        assert "regularity_irregular" not in _ids(_gen(level=2, pattern=pat_few_days, sets=sets))

    def test_consistency_good_positive_feedback(self):
        days = [27, 25, 23, 21, 19, 17, 15, 13, 11, 9, 7, 5]
        sets = [_row(d) for d in days]
        pat = {"regularity_cv": 0.3, "distinct_days": 12}
        out = _gen(level=2, pattern=pat, sets=sets)
        assert "consistency_good" in _ids(out)
        assert "frequency_low" not in _ids(out)


class TestProgressionRules:
    def test_stagnation_fires_on_flat_e1rm(self):
        # Basis (30 Tage her): 100x5. Letzte 2 Wochen: gleiche Leistung -> stagniert.
        sets = [_row(30, weight=100, reps=5) for _ in range(3)]
        sets += [_row(d, weight=100, reps=5) for d in (10, 8, 5)]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 4})
        stag = [s for s in out if s["id"] == "stagnation_bench_press"]
        assert len(stag) == 1
        assert stag[0]["severity"] == "warning"
        assert stag[0]["params"]["best_e1rm_recent"] == stag[0]["params"]["best_e1rm_baseline"]

    def test_stagnation_silent_when_improving(self):
        sets = [_row(30, weight=100, reps=5) for _ in range(3)]
        sets += [_row(d, weight=110, reps=5) for d in (10, 8, 5)]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 4})
        assert not [s for s in out if s["id"].startswith("stagnation_")]

    def test_stagnation_needs_minimum_sessions(self):
        # Nur 2 Sessions im Fenster -> unter stagnation_min_sessions (3)
        sets = [_row(30, weight=100, reps=5) for _ in range(3)]
        sets += [_row(d, weight=100, reps=5) for d in (10, 8)]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 3})
        assert not [s for s in out if s["id"].startswith("stagnation_")]

    def test_stagnation_no_baseline_no_suggestion(self):
        # Keine älteren Daten -> keine Vergleichsbasis -> kein Raten
        sets = [_row(d, weight=100, reps=5) for d in (10, 8, 5)]
        out = _gen(level=2, sets=sets, pattern={"regularity_cv": 0.5, "distinct_days": 3})
        assert not [s for s in out if s["id"].startswith("stagnation_")]


class TestGoalRules:
    def test_goal_gap_fires_when_target_ahead(self):
        # Ziel 100x5 -> required e1RM = Epley(100,5); aktuelle Bestleistung niedriger
        sets = [_row(5, weight=80, reps=5), _row(3, weight=80, reps=5)]
        goals = {"bench_press": {"target_weight": 100.0, "target_reps": 5.0}}
        out = _gen(level=2, sets=sets, goals=goals,
                    names={"bench_press": "Bankdrücken"})
        gap = [s for s in out if s["id"] == "goal_gap_bench_press"]
        assert len(gap) == 1
        required = _strength_mod.estimate_1rm(100.0, 5)
        assert gap[0]["params"]["required_e1rm"] == round(required, 1)
        assert gap[0]["params"]["gap_kg"] > 0
        assert "Bankdrücken" in gap[0]["message_de"]

    def test_goal_achieved_fires_when_target_met(self):
        sets = [_row(5, weight=120, reps=5)]
        goals = {"bench_press": {"target_weight": 100.0, "target_reps": 5.0}}
        out = _gen(level=2, sets=sets, goals=goals)
        assert "goal_achieved_bench_press" in _ids(out)

    def test_goal_without_history_does_not_guess(self):
        # Ziel gesetzt, aber keine Satzhistorie für diese Übung -> keine Suggestion
        goals = {"bench_press": {"target_weight": 100.0, "target_reps": 5.0}}
        out = _gen(level=2, sets=[], goals=goals)
        assert not [s for s in out if s["id"].startswith("goal_")]

    def test_goal_reps_one_is_measured_1rm(self):
        # Ziel 100x1 -> required = 100 (gemessenes 1RM); aktuell 100x1 -> erreicht
        sets = [_row(5, weight=100, reps=1)]
        goals = {"bench_press": {"target_weight": 100.0, "target_reps": 1.0}}
        out = _gen(level=2, sets=sets, goals=goals)
        assert "goal_achieved_bench_press" in _ids(out)


class TestStrengthProfile:
    def test_relative_strength_focus_only_level3(self):
        sets = [_row(d, weight=60, reps=5) for d in (10, 8, 5)]
        pat = {"regularity_cv": 0.3, "distinct_days": 20}
        assert "relative_strength_focus" not in _ids(_gen(level=2, pattern=pat, sets=sets, bodyweight=76.8))
        out = _gen(level=3, pattern=pat, sets=sets, bodyweight=76.8)
        focus = [s for s in out if s["id"] == "relative_strength_focus"]
        assert len(focus) == 1
        assert focus[0]["params"]["tier"] == "novice"  # 60x5 -> e1RM 70 -> 70/76.8 = 0.91

    def test_relative_strength_needs_bodyweight(self):
        sets = [_row(d, weight=60, reps=5) for d in (10, 8, 5)]
        pat = {"regularity_cv": 0.3, "distinct_days": 20}
        out = _gen(level=3, pattern=pat, sets=sets, bodyweight=None)
        assert "relative_strength_focus" not in _ids(out)


# --------------------------------------------------------------------------- #
# Contract: Sortierung + Form
# --------------------------------------------------------------------------- #

class TestContract:
    def test_warnings_before_infos(self):
        sets = [_row(d, weight=100, reps=5) for d in (25, 20, 15, 10, 5)]
        goals = {"bench_press": {"target_weight": 200.0, "target_reps": 5.0}}
        out = _gen(level=2, sets=sets, goals=goals,
                    pattern={"regularity_cv": 0.5, "distinct_days": 5})
        severities = [s["severity"] for s in out]
        assert severities == sorted(severities, key=lambda s: _coach_mod.SEVERITY_ORDER[s])

    def test_suggestion_shape(self):
        out = _gen(level=1)
        assert out, "Level 1 ohne Daten muss mindestens eine Suggestion liefern"
        for s in out:
            assert set(s.keys()) == {"id", "severity", "category", "message_de", "params"}
            assert s["severity"] in ("info", "warning")
            assert isinstance(s["params"], dict)

    def test_garbage_inputs_do_not_raise(self):
        # Robustheit: None/müll kann nicht crashen
        out = _coach_mod.generate_coaching_suggestions(
            level=0, pattern=None, recent_sets=None, goals=None,
            bodyweight=None, exercise_names=None, now=None, config=None,
        )
        assert isinstance(out, list)
        assert _ids(out)  # level 0 -> gecappt auf 1 -> data_thin


# --------------------------------------------------------------------------- #
# Coordinator-Wiring
# --------------------------------------------------------------------------- #

class TestCoordinatorWiring:
    def _make_coord(self, pattern, sets_since=None, goals=None, bodyweight=None):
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
        coord._store.async_get_user_sets_since = AsyncMock(return_value=sets_since or [])
        coord._store.async_get_user_sets = AsyncMock(return_value=[])
        coord._users = [{"id": "u1"}]
        coord._user_statistics = {}
        coord._user_strength_goals = {"u1": goals or {}}
        coord._user_profiles = {}
        coord._exercise_metric_stats_per_user = {}
        coord._user_bodyweights = {"u1": bodyweight} if bodyweight is not None else {}
        coord._exercise_by_id = {}
        coord._locale = "de"
        return coord

    def test_refresh_populates_coaching(self):
        coord = self._make_coord(
            {"total_sets": 40, "distinct_days": 10, "weeks_span": 5.0,
             "regularity_cv": 0.5, "first_at": None, "last_at": None},
            sets_since=[_row(5), _row(3), _row(1)],
        )
        asyncio.run(coord._refresh_user_statistics())
        coaching = coord._user_statistics["u1"]["coaching"]
        assert isinstance(coaching["suggestions"], list)
        assert coaching["generated_at"]
        assert coord.get_user_coaching_suggestions("u1") == coaching["suggestions"]

    def test_coaching_defaults_for_unknown_user(self):
        coord = _coord_mod.HAFitnessCoordinator.__new__(
            _coord_mod.HAFitnessCoordinator
        )
        # Phase 3c: State-Attribute fuer _refresh_user_statistics (Partial-Instanz ohne __init__)
        coord._muscle_groups = []
        coord._muscle_group_by_id = {}
        coord._exercise_muscle_group_map_by_exercise = {}
        coord._user_statistics = {}
        assert coord.get_user_coaching_suggestions("nobody") == []
        assert coord.get_user_coaching("nobody") == {"suggestions": [], "generated_at": None}

    def test_goals_flow_into_engine(self):
        # Ziel 100x5, aktuelle Leistung 80x5 -> goal_gap muss durchrutschen
        sets = [_row(5, weight=80, reps=5), _row(3, weight=80, reps=5)]
        coord = self._make_coord(
            {"total_sets": 40, "distinct_days": 10, "weeks_span": 5.0,
             "regularity_cv": 0.5, "first_at": None, "last_at": None},
            sets_since=sets,
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5.0}},
        )
        asyncio.run(coord._refresh_user_statistics())
        ids = _ids(coord.get_user_coaching_suggestions("u1"))
        assert "goal_gap_bench_press" in ids


# --------------------------------------------------------------------------- #
# Storage: _get_user_sets_since
# --------------------------------------------------------------------------- #

class TestStorageSetsSince:
    @pytest.fixture()
    def store(self, tmp_path):
        class _FakeConfig:
            def path(self, *parts):
                joined = os.path.join(str(tmp_path), *parts)
                os.makedirs(os.path.dirname(joined), exist_ok=True)
                return joined

        fake_hass = SimpleNamespace(config=_FakeConfig())
        store = _storage_mod.HAFitnessStore(fake_hass)
        store._initialize()
        yield store

    def test_filters_by_user_and_since(self, store):
        def _save(uid, day, weight):
            dt = datetime(2026, 12, day, 12, 0, 0, tzinfo=timezone.utc)
            store._save_set(uid, None, "bench_press", "bench_press", None,
                           weight, 5, weight * 5, None, dt, metric_type="strength")

        _save("u1", 1, 100.0)
        _save("u1", 10, 90.0)
        _save("u2", 5, 80.0)

        cutoff = datetime(2026, 12, 5, 0, 0, 0, tzinfo=timezone.utc).isoformat()
        rows_u1 = store._get_user_sets_since("u1", cutoff)
        rows_u2 = store._get_user_sets_since("u2", cutoff)
        # Cutoff = 2026-12-05: die day-1-Zeile (100 kg) liegt DAVOR und muss
        # rausgefiltert werden; nur die day-10-Zeile (90 kg) überlebt den Filter.
        assert len(rows_u1) == 1
        assert rows_u1[0]["weight"] == 90.0
        assert len(rows_u2) == 1
        assert rows_u2[0]["weight"] == 80.0

    def test_empty_for_unknown_user(self, store):
        assert store._get_user_sets_since("ghost", "2020-01-01T00:00:00+00:00") == []
