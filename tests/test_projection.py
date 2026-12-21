"""Phase 2c — Tests für die Projektions-Engine (projection.py).

Deckt ab:
- Stärke-Ziel-Projektion: projected/achieved/no_progress/data_thin/no_goal,
  Least-Squares-Trend, Long-Horizon-Flag, Cardio-Filter, Müll-Eingaben
- Datenlage-Projektion: L1->L2, L2->L3 (+Regularity-Hinweis), max_level,
  inactive, blocked, Wochen-Bottleneck
- build_user_projections: Bundle-Form, Ziele-Throughput
- Coaching-Engine-Integration: projections-Kwarg -> projection_-Suggestions
- Coordinator-Wiring: _refresh_user_statistics bevorratet projections;
  get_user_projections Defaults
- Sensor-Attribute: Strength-Goal-Sensor + Coaching-Level-Sensor tragen
  die Projektion
"""

from __future__ import annotations

import asyncio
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
from custom_components.ha_fitness import projection as _proj_mod
from custom_components.ha_fitness import sensor as _sensor_mod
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


def _project(*, target_weight=None, target_reps=None, rows=None, config=None):
    return _proj_mod.project_strength_goal(
        exercise_id="bench_press",
        exercise_name="Bankdrücken",
        target_weight=target_weight,
        target_reps=target_reps,
        rows=rows or [],
        now=NOW,
        config=config,
    )


def _rising_rows(step_kg: float = 2.0, day_step: int = 8, n_days: int = 6) -> list[dict]:
    """n_days distintos Übungstage im Abstand day_step, Gewicht steigt linear."""
    rows = []
    for i in range(n_days):
        days_ago = (n_days - 1 - i) * day_step
        rows.append(_row(days_ago, weight=60.0 + i * step_kg, reps=5))
    return rows


# --------------------------------------------------------------------------- #
# Achse 1: Stärke-Ziel-Projektion
# --------------------------------------------------------------------------- #

class TestStrengthGoalProjection:
    def test_projected_with_rising_history(self):
        # 6 Tage im Abstand 8 (Spanne 40), Gewicht +2 kg/Tag-Schritt ->
        # e1RM-Steigung exakt 2*1.1665/8 kg/Tag = 2.041 kg/Woche.
        out = _project(target_weight=100.0, target_reps=5,
                       rows=_rising_rows(step_kg=2.0, day_step=8, n_days=6))
        assert out["status"] == "projected"
        assert out["weekly_gain_kg"] == pytest.approx(2.041, abs=0.01)
        assert out["weeks_until_goal"] == pytest.approx(17.1, abs=0.3)
        assert isinstance(out["sessions_until_goal"], int)
        assert out["sessions_until_goal"] >= 1
        assert out["long_horizon"] is False
        assert out["gap_kg"] == pytest.approx(116.65 - 70.0 * 1.1665, abs=0.01)
        assert "Bankdrücken" in out["message_de"]

    def test_achieved_when_target_met(self):
        out = _project(target_weight=50.0, target_reps=5,
                       rows=_rising_rows(step_kg=2.0, day_step=8, n_days=6))
        assert out["status"] == "achieved"
        assert out["sessions_until_goal"] == 0
        assert out["weeks_until_goal"] == 0.0

    def test_no_progress_when_flat(self):
        rows = [_row(days_ago=d, weight=80.0, reps=5) for d in (40, 32, 24, 16, 8, 0)]
        out = _project(target_weight=200.0, target_reps=5, rows=rows)
        assert out["status"] == "no_progress"
        assert out["sessions_until_goal"] is None
        assert out["weekly_gain_kg"] == pytest.approx(0.0)

    def test_data_thin_when_too_few_exercise_days(self):
        # Ziel deutlich über aktuell (gap > 0), damit der Tages-Check greift.
        rows = [_row(days_ago=30), _row(days_ago=0)]
        out = _project(target_weight=200.0, target_reps=5, rows=rows)
        assert out["status"] == "data_thin"
        assert out["sessions_until_goal"] is None

    def test_data_thin_when_span_too_short(self):
        # 6 distintos Tage, aber alles innerhalb 5 Tagen -> Spanne < 21.
        rows = [_row(days_ago=d) for d in (8, 7, 6, 5, 4, 3)]
        out = _project(target_weight=200.0, target_reps=5, rows=rows)
        assert out["status"] == "data_thin"

    def test_data_thin_without_history(self):
        out = _project(target_weight=100.0, target_reps=5, rows=[])
        assert out["status"] == "data_thin"
        assert out["current_e1rm"] is None
        assert "Keine Trainings-Historie" in out["message_de"]

    def test_no_goal_when_target_invalid(self):
        out = _project(target_weight=None, target_reps=5,
                       rows=_rising_rows())
        assert out["status"] == "no_goal"
        out2 = _project(target_weight=0.0, target_reps=5, rows=_rising_rows())
        assert out2["status"] == "no_goal"

    def test_long_horizon_flag(self):
        # winziger Fortschritt + großes Ziel -> Wochen > 52 -> Flag.
        out = _project(target_weight=200.0, target_reps=5,
                       rows=_rising_rows(step_kg=0.5, day_step=8, n_days=6))
        assert out["status"] == "projected"
        assert out["long_horizon"] is True
        assert out["weeks_until_goal"] > 52.0

    def test_cardio_rows_are_ignored(self):
        rows = [_row(days_ago=d, metric_type="cardio") for d in (40, 32, 24, 16, 8, 0)]
        out = _project(target_weight=100.0, target_reps=5, rows=rows)
        assert out["status"] == "data_thin"

    def test_custom_config_min_days(self):
        cfg = _proj_mod.ProjectionConfig(min_exercise_days=8)
        out = _project(target_weight=100.0, target_reps=5,
                       rows=_rising_rows(n_days=6), config=cfg)
        assert out["status"] == "data_thin"

    def test_reps_one_goal_uses_measured_1rm(self):
        # reps=1 => gemessener 1RM (kein Epley-Boost) — Konvention aus Phase 1.
        rows = [_row(days_ago=d, weight=100.0, reps=1) for d in (40, 32, 24, 16, 8, 0)]
        out = _project(target_weight=120.0, target_reps=1, rows=rows)
        assert out["required_e1rm"] == 120.0
        assert out["current_e1rm"] == 100.0
        assert out["gap_kg"] == pytest.approx(20.0)
        # Flat -> no_progress (kein Fortschritt, aber Ziel fehlt 20 kg).
        assert out["status"] == "no_progress"

    def test_garbage_inputs_do_not_raise(self):
        junk = [
            {"created_at": None, "weight": None, "reps": None},
            {"created_at": "nicht-ein-datum", "weight": "viel", "reps": "vieles"},
            {"created_at": NOW.isoformat(), "weight": -5, "reps": 0},
            {},
        ]
        out = _project(target_weight="kaputt", target_reps="kaputt", rows=junk)
        assert out["status"] in {"no_goal", "data_thin"}


class TestLeastSquares:
    def test_exact_line(self):
        slope = _proj_mod._least_squares_slope([(0.0, 0.0), (8.0, 2.0), (16.0, 4.0)])
        assert slope == pytest.approx(0.25)

    def test_single_point_is_none(self):
        assert _proj_mod._least_squares_slope([(5.0, 3.0)]) is None

    def test_constant_x_is_none(self):
        assert _proj_mod._least_squares_slope([(1.0, 2.0), (1.0, 4.0)]) is None

    def test_empty_is_none(self):
        assert _proj_mod._least_squares_slope([]) is None


# --------------------------------------------------------------------------- #
# Achse 2: Datenlage-Projektion
# --------------------------------------------------------------------------- #

def _pattern(total_sets=10, distinct_days=3, weeks_span=1.0, cv=0.5):
    return {
        "total_sets": total_sets,
        "distinct_days": distinct_days,
        "weeks_span": weeks_span,
        "regularity_cv": cv,
    }


class TestDataBasisProjection:
    def test_l1_to_l2_projected(self):
        # 6 Kraft-Tage in den letzten 28 Tagen -> freq 1.5/Woche.
        sets = [_row(days_ago=d) for d in (0, 3, 6, 9, 12, 15)]
        out = _proj_mod.project_data_basis(
            level=1, pattern=_pattern(), recent_sets=sets, now=NOW
        )
        assert out["status"] == "projected"
        assert out["next_level"] == 2
        assert out["deficits"] == {"sets": 20, "days": 5, "weeks": 3.0}
        # Bottleneck = Sätze: 20 Sätze bei 1.5 Kraft-Sätzen/Woche ≈ 13.3 Wochen.
        assert out["weeks"] == pytest.approx(13.3, abs=0.2)
        assert out["sessions"] == pytest.approx(20, abs=1)

    def test_l2_to_l3_with_regularity_hint(self):
        sets = [_row(days_ago=d) for d in (0, 4, 8, 12, 16, 20, 24, 27)]
        out = _proj_mod.project_data_basis(
            level=2,
            pattern=_pattern(total_sets=60, distinct_days=12, weeks_span=6.0, cv=1.5),
            recent_sets=sets,
            now=NOW,
        )
        assert out["status"] == "projected"
        assert out["next_level"] == 3
        assert "Level 3" in out["message_de"]
        # Level 3 braucht regelmäßigen Rhythmus (CV <= 1.0) -> Hinweis muss folgen.
        assert "CV" in out["message_de"]

    def test_max_level_at_three(self):
        out = _proj_mod.project_data_basis(
            level=3, pattern=_pattern(), recent_sets=[], now=NOW
        )
        assert out["status"] == "max_level"
        assert out["next_level"] is None

    def test_inactive_without_recent_training(self):
        out = _proj_mod.project_data_basis(
            level=1, pattern=_pattern(), recent_sets=[], now=NOW
        )
        assert out["status"] == "inactive"
        assert out["sessions"] is None

    def test_blocked_when_strength_sets_missing(self):
        # User trainiert (Frequenz > 0), aber nur Cardio -> keine Kraft-Sätze.
        sets = [_row(days_ago=d, metric_type="cardio") for d in (0, 5, 10)]
        out = _proj_mod.project_data_basis(
            level=1, pattern=_pattern(), recent_sets=sets, now=NOW
        )
        assert out["status"] == "blocked"
        assert out["sessions"] is None

    def test_level2_regularity_cap_blocks_level3(self):
        # LIVE-Entdeckung 21.12.: Level 2 kann VOM CV-CAP kommen (Lucas:
        # CV 1.62 > 1.0), nicht vom Umfang. Umfang erfüllt (110 Sätze,
        # 26 Tage, 13 Wo) -> Deficits 0/0/0, aber reg_capped => BLOCKED.
        sets = [_row(days_ago=d) for d in (0, 4, 8, 12)]
        out = _proj_mod.project_data_basis(
            level=2,
            pattern=_pattern(total_sets=110, distinct_days=26, weeks_span=13.0, cv=1.62),
            recent_sets=sets,
            now=NOW,
        )
        assert out["status"] == "blocked"
        assert out["next_level"] == 3
        assert out["deficits"] == {"sets": 0, "days": 0, "weeks": 0.0}
        assert "CV" in out["message_de"]
        # Keine erfundene Session-Zahl.
        assert out["sessions"] is None

    def test_level2_regularity_cap_inactive_message(self):
        # Inaktiv-Fenster + CV-Cap: Message nennt den Regelmäßigkeits-Engpass.
        out = _proj_mod.project_data_basis(
            level=2, pattern=_pattern(cv=1.62), recent_sets=[], now=NOW
        )
        assert out["status"] == "inactive"
        assert "CV" in out["message_de"]

    def test_level2_no_cap_when_cv_within_limit(self):
        # CV <= Cap => kein Cap-Verhalten; alter Pfad bleibt (projected).
        sets = [_row(days_ago=d) for d in (0, 4, 8, 12, 16, 20, 24, 27)]
        out = _proj_mod.project_data_basis(
            level=2,
            pattern=_pattern(total_sets=60, distinct_days=12, weeks_span=6.0, cv=0.5),
            recent_sets=sets,
            now=NOW,
        )
        assert out["status"] == "projected"
        assert out["next_level"] == 3
        assert "CV" not in out["message_de"] or "CV ≤" not in out["message_de"]

    def test_weeks_deficit_can_be_bottleneck(self):
        # Sätze + Tage erfüllt, aber Wochen-Spanne zu kurz -> Wochen-Bottleneck.
        sets = [_row(days_ago=d) for d in (0, 4, 8, 12, 16, 20, 24, 27)]
        out = _proj_mod.project_data_basis(
            level=1,
            pattern=_pattern(total_sets=30, distinct_days=8, weeks_span=2.0),
            recent_sets=sets,
            now=NOW,
        )
        assert out["status"] == "projected"
        assert out["deficits"] == {"sets": 0, "days": 0, "weeks": 2.0}
        assert out["weeks"] == pytest.approx(2.0)
        assert out["sessions"] == pytest.approx(4, abs=1)  # 2 Wochen * 2 Trainings/Woche


# --------------------------------------------------------------------------- #
# Bundle + Engine-Integration
# --------------------------------------------------------------------------- #

class TestBuildUserProjections:
    def test_bundle_shape_and_goal_throughput(self):
        sets = _rising_rows(step_kg=2.0, day_step=8, n_days=6)
        out = _proj_mod.build_user_projections(
            level=2,
            pattern=_pattern(total_sets=40, distinct_days=10, weeks_span=5.0),
            recent_sets=sets,
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5}},
            exercise_names={"bench_press": "Bankdrücken"},
            now=NOW,
        )
        assert set(out) == {"strength_goals", "data_basis", "generated_at"}
        assert out["generated_at"]
        proj = out["strength_goals"]["bench_press"]
        assert proj["status"] == "projected"
        assert proj["exercise_name"] == "Bankdrücken"
        assert out["data_basis"]["status"] in {"projected", "inactive", "blocked", "max_level"}

    def test_empty_goals_still_yields_data_basis(self):
        out = _proj_mod.build_user_projections(
            level=1, pattern=_pattern(), recent_sets=[], goals={}, now=NOW
        )
        assert out["strength_goals"] == {}
        assert out["data_basis"]["status"] == "inactive"

    def test_goals_without_history_do_not_guess(self):
        out = _proj_mod.build_user_projections(
            level=1,
            pattern=_pattern(),
            recent_sets=[],
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5}},
            now=NOW,
        )
        assert out["strength_goals"]["bench_press"]["status"] == "data_thin"


class TestCoachingEngineProjections:
    def _bundle(self):
        sets = _rising_rows(step_kg=2.0, day_step=8, n_days=6)
        return _proj_mod.build_user_projections(
            level=1,
            pattern=_pattern(total_sets=10, distinct_days=3, weeks_span=1.0),
            recent_sets=sets,
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5}},
            exercise_names={"bench_press": "Bankdrücken"},
            now=NOW,
        )

    def _gen(self, projections=None, level=1):
        return _coach_mod.generate_coaching_suggestions(
            level=level,
            pattern=_pattern(),
            recent_sets=[],
            goals={},
            exercise_names={},
            now=NOW,
            projections=projections,
        )

    def test_projection_suggestion_appears(self):
        suggestions = self._gen(projections=self._bundle())
        ids = [s["id"] for s in suggestions]
        assert "projection_bench_press" in ids
        proj = next(s for s in suggestions if s["id"] == "projection_bench_press")
        assert proj["category"] == "projection"
        assert proj["severity"] == "info"
        assert proj["params"]["exercise_id"] == "bench_press"
        assert proj["params"]["sessions_until_goal"] >= 1

    def test_data_basis_progress_appears_when_projected(self):
        bundle = self._bundle()
        # Datenlage-Achse artificially auf projected zwingen für den Kanal-Test.
        bundle["data_basis"] = {
            "status": "projected", "level": 1, "next_level": 2,
            "weeks": 13.3, "sessions": 20,
            "deficits": {"sets": 20, "days": 5, "weeks": 3.0},
            "message_de": "test",
        }
        suggestions = self._gen(projections=bundle)
        ids = [s["id"] for s in suggestions]
        assert "data_basis_progress" in ids

    def test_backward_compatible_without_projections(self):
        suggestions = self._gen(projections=None)
        ids = [s["id"] for s in suggestions]
        assert not any(i.startswith("projection_") for i in ids)
        assert "data_basis_progress" not in ids

    def test_non_projected_statuses_do_not_leak(self):
        bundle = self._bundle()
        bundle["strength_goals"]["bench_press"]["status"] = "data_thin"
        suggestions = self._gen(projections=bundle)
        ids = [s["id"] for s in suggestions]
        assert "projection_bench_press" not in ids


# --------------------------------------------------------------------------- #
# Coordinator-Wiring
# --------------------------------------------------------------------------- #

def _make_coord(pattern, sets_since=None, goals=None):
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
    coord._user_bodyweights = {}
    coord._exercise_by_id = {}
    coord._locale = "de"
    coord.display_name = "HAGym"
    return coord


class TestCoordinatorProjectionsWiring:
    def test_refresh_populates_projections(self):
        sets = _rising_rows(step_kg=2.0, day_step=8, n_days=6)
        coord = _make_coord(
            {"total_sets": 40, "distinct_days": 10, "weeks_span": 5.0,
             "regularity_cv": 0.5, "first_at": None, "last_at": None},
            sets_since=sets,
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5}},
        )
        asyncio.run(coord._refresh_user_statistics())
        projections = coord.get_user_projections("u1")
        assert projections["strength_goals"]["bench_press"]["status"] == "projected"
        assert projections["data_basis"]["status"] in {
            "projected", "inactive", "blocked", "max_level"
        }
        assert projections["generated_at"]

    def test_defaults_for_unknown_user(self):
        coord = _make_coord({}, sets_since=[], goals=None)
        assert coord.get_user_projections("nobody") == {
            "strength_goals": {}, "data_basis": {}, "generated_at": None
        }

    def test_projection_suggestion_flows_into_coaching(self):
        sets = _rising_rows(step_kg=2.0, day_step=8, n_days=6)
        coord = _make_coord(
            {"total_sets": 40, "distinct_days": 10, "weeks_span": 5.0,
             "regularity_cv": 0.5, "first_at": None, "last_at": None},
            sets_since=sets,
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5}},
        )
        asyncio.run(coord._refresh_user_statistics())
        ids = [s["id"] for s in coord.get_user_coaching_suggestions("u1")]
        assert "projection_bench_press" in ids


# --------------------------------------------------------------------------- #
# Sensor-Attribute (Phase-2c-Andockung)
# --------------------------------------------------------------------------- #

class TestSensorProjectionAttrs:
    def _coord_with_projections(self, bundle):
        coord = _make_coord({}, sets_since=[], goals=None)
        coord._user_statistics = {"u1": {"projections": bundle, "data_quality": {"level": 1}}}
        return coord

    def test_strength_goal_sensor_exposes_projection(self):
        bundle = _proj_mod.build_user_projections(
            level=1,
            pattern=_pattern(),
            recent_sets=_rising_rows(step_kg=2.0, day_step=8, n_days=6),
            goals={"bench_press": {"target_weight": 100.0, "target_reps": 5}},
            exercise_names={"bench_press": "Bankdrücken"},
            now=NOW,
        )
        coord = self._coord_with_projections(bundle)
        coord._user_strength_goals = {"u1": {"bench_press": {"target_weight": 100.0, "target_reps": 5.0}}}
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        sensor = _sensor_mod.HAFitnessStrengthGoalSensor(coord, entry, user, "bench_press")
        attrs = sensor.extra_state_attributes
        proj = attrs["projection"]
        assert proj is not None
        assert proj["status"] == "projected"
        assert proj["sessions_until_goal"] >= 1

    def test_strength_goal_sensor_projection_none_without_cache(self):
        coord = _make_coord({}, sets_since=[], goals=None)
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        sensor = _sensor_mod.HAFitnessStrengthGoalSensor(coord, entry, user, "bench_press")
        assert sensor.extra_state_attributes["projection"] is None

    def test_coaching_level_sensor_exposes_data_basis_projection(self):
        bundle = _proj_mod.build_user_projections(
            level=1, pattern=_pattern(), recent_sets=[], goals={}, now=NOW
        )
        coord = self._coord_with_projections(bundle)
        entry = SimpleNamespace(entry_id="testentry")
        user = {"id": "u1", "display_name": "Lucas"}
        sensor = _sensor_mod.HAFitnessCoachingLevelSensor(coord, entry, user)
        attrs = sensor.extra_state_attributes
        assert attrs["projection"] == bundle["data_basis"]
        assert attrs["projection"]["status"] == "inactive"
