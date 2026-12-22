"""Tests für Muscle Body Map — periodische Muskelgruppen-Aktivität (P3).

Vertrag (Lucas-Entscheidungen 22.12.2026):
- Trainingstage/Satzanzahl nur primary+secondary; Volumen über alle Rollen
- gewichtetes Volumen = weight * reps * (2 wenn double_count) * weight_factor
- Warmup: Volumen 0, zählt aber als Satz/Tag
- Zeitraumgrenze now - N Tage (UTC), inklusiv
- metric_type != strength wird übersprungen
- all_group_ids -> Gruppen ohne Daten mit Null-Werten
- Legacy: fehlende Rolle -> secondary; weight_factor fehlt -> 0.0
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.muscle_activity import (
    DEFAULT_PERIOD,
    PERIOD_DAYS,
    build_user_muscle_activity,
)

NOW = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
# Cutoffs: 7d -> 2026-12-15T12:00, 14d -> 2026-12-08T12:00,
#          28d -> 2026-11-24T12:00, 84d -> 2026-09-29T12:00
RECENT = "2026-12-21T10:00:00+00:00"  # alle Zeiträume
MID = "2026-12-10T10:00:00+00:00"  # 14/28/84, nicht 7
OLD = "2026-12-01T10:00:00+00:00"  # 28/84, nicht 7/14
ANCIENT = "2026-10-01T10:00:00+00:00"  # 84, nicht 28
TOO_OLD = "2026-09-01T10:00:00+00:00"  # kein Zeitraum


def _row(exercise_id, weight, reps, created_at, **extra):
    row = {
        "exercise_id": exercise_id,
        "weight": weight,
        "reps": reps,
        "created_at": created_at,
    }
    row.update(extra)
    return row


def _map(*entries):
    out = {}
    for exercise_id, mappings in entries:
        out[exercise_id] = [
            {"muscle_group_id": mg_id, "role": role, "weight_factor": wf}
            for mg_id, role, wf in mappings
        ]
    return out


class TestBasics:
    def test_empty_inputs(self):
        assert build_user_muscle_activity([], {}) == {}
        assert build_user_muscle_activity([_row("x", 10, 5, RECENT)], {}) == {}

    def test_all_group_ids_zeroed(self):
        out = build_user_muscle_activity([], {}, all_group_ids=["chest", "biceps"])
        assert set(out) == {"chest", "biceps"}
        assert out["chest"]["last_trained"] is None
        assert out["chest"]["days_since_last"] is None
        assert out["chest"]["periods"] == {}  # leere Perioden werden weggelassen

    def test_default_period_constant(self):
        assert DEFAULT_PERIOD == "last_28_days"
        assert PERIOD_DAYS == {
            "last_7_days": 7,
            "last_14_days": 14,
            "last_28_days": 28,
            "last_12_weeks": 84,
        }


class TestPeriodFiltering:
    def test_period_boundaries(self):
        m = _map(("bench", (("chest", "primary", 1.0),)))
        out = build_user_muscle_activity(
            [_row("bench", 100, 5, ts) for ts in (RECENT, MID, OLD, ANCIENT, TOO_OLD)],
            m,
            now=NOW,
        )
        periods = out["chest"]["periods"]
        assert periods["last_7_days"]["sets"] == 1
        assert periods["last_14_days"]["sets"] == 2
        assert periods["last_28_days"]["sets"] == 3
        assert periods["last_12_weeks"]["sets"] == 4
        assert periods["last_12_weeks"]["training_days"] == 4

    def test_same_day_multiple_sets_count_one_day(self):
        m = _map(("bench", (("chest", "primary", 1.0),)))
        out = build_user_muscle_activity(
            [
                _row("bench", 100, 5, "2026-12-21T08:00:00+00:00"),
                _row("bench", 100, 5, "2026-12-21T09:00:00+00:00"),
                _row("bench", 100, 5, "2026-12-21T10:00:00+00:00"),
            ],
            m,
            now=NOW,
        )
        p = out["chest"]["periods"]["last_7_days"]
        assert p["training_days"] == 1
        assert p["sets"] == 3
        assert p["weighted_volume"] == 1500.0


class TestRolesAndVolume:
    def test_stabilizer_volume_counts_but_not_days_or_sets(self):
        m = _map(
            ("squat", (("quadriceps", "primary", 0.6), ("core", "stabilizer", 0.4)))
        )
        out = build_user_muscle_activity([_row("squat", 100, 5, RECENT)], m, now=NOW)
        p = out["core"]["periods"]["last_28_days"]
        assert p["training_days"] == 0
        assert p["sets"] == 0
        assert p["weighted_volume"] == 200.0  # 100*5*0.4
        q = out["quadriceps"]["periods"]["last_28_days"]
        assert q["training_days"] == 1 and q["sets"] == 1
        assert q["weighted_volume"] == 300.0

    def test_secondary_counts(self):
        m = _map(("bench", (("triceps", "secondary", 0.3),)))
        out = build_user_muscle_activity([_row("bench", 100, 5, RECENT)], m, now=NOW)
        assert out["triceps"]["periods"]["last_28_days"]["training_days"] == 1

    def test_double_count_doubles_volume(self):
        m = _map(("curl", (("biceps", "primary", 1.0),)))
        out = build_user_muscle_activity(
            [_row("curl", 12, 10, RECENT)],
            m,
            now=NOW,
            double_count_by_exercise={"curl": True},
        )
        assert out["biceps"]["periods"]["last_28_days"]["weighted_volume"] == 240.0

    def test_warmup_volume_zero_but_counts_as_set(self):
        m = _map(("bench", (("chest", "primary", 1.0),)))
        out = build_user_muscle_activity(
            [
                _row("bench", 50, 10, RECENT, set_type="warmup"),
                _row("bench", 100, 5, RECENT),
            ],
            m,
            now=NOW,
        )
        p = out["chest"]["periods"]["last_28_days"]
        assert p["weighted_volume"] == 500.0
        assert p["sets"] == 2
        assert p["training_days"] == 1

    def test_cardio_skipped(self):
        m = _map(("run", (("quadriceps", "primary", 1.0),)))
        out = build_user_muscle_activity(
            [_row("run", 0, 0, RECENT, metric_type="cardio")], m, now=NOW
        )
        assert out == {}

    def test_unmapped_exercise_ignored(self):
        out = build_user_muscle_activity(
            [_row("ghost", 100, 5, RECENT)], _map(("bench", (("chest", "primary", 1.0),))), now=NOW
        )
        assert out == {}


class TestLastTrainedAndTop:
    def test_last_trained_uses_full_history(self):
        m = _map(("bench", (("chest", "primary", 1.0),)))
        out = build_user_muscle_activity([_row("bench", 100, 5, TOO_OLD)], m, now=NOW)
        assert out["chest"]["last_trained"] == "2026-09-01"
        assert out["chest"]["days_since_last"] == 112
        assert "last_12_weeks" not in out["chest"]["periods"]  # leer -> weggelassen

    def test_top_exercises_ranked_by_weighted_volume(self):
        m = _map(
            ("bench", (("chest", "primary", 1.0),)),
            ("fly", (("chest", "primary", 1.0),)),
            ("press", (("chest", "primary", 1.0),)),
            ("dip", (("chest", "primary", 1.0),)),
        )
        out = build_user_muscle_activity(
            [
                _row("fly", 20, 10, RECENT),
                _row("bench", 100, 5, RECENT),
                _row("press", 60, 5, RECENT),
                _row("dip", 10, 5, RECENT),
            ],
            m,
            now=NOW,
            exercise_names={"bench": "Bankdrücken", "fly": "Butterfly"},
        )
        top = out["chest"]["periods"]["last_28_days"]["top_exercises"]
        assert [t["name"] for t in top] == ["Bankdrücken", "press", "Butterfly"]
        assert top[0]["name"] == "Bankdrücken"
        assert top[0]["weighted_volume"] == 500.0
        assert top[0]["sets"] == 1


class TestLegacy:
    def test_missing_role_defaults_secondary_missing_factor_zero(self):
        m = {"curl": [{"muscle_group_id": "biceps"}]}
        out = build_user_muscle_activity([_row("curl", 12, 10, RECENT)], m, now=NOW)
        p = out["biceps"]["periods"]["last_28_days"]
        assert p["training_days"] == 1  # secondary counts
        assert p["weighted_volume"] == 0.0  # no factor -> 0

    def test_legacy_factor_above_one_not_clamped(self):
        m = _map(("bench", (("chest", "primary", 1.5),)))
        out = build_user_muscle_activity([_row("bench", 100, 5, RECENT)], m, now=NOW)
        assert out["chest"]["periods"]["last_28_days"]["weighted_volume"] == 750.0

    def test_bad_created_at_ignored(self):
        m = _map(("bench", (("chest", "primary", 1.0),)))
        out = build_user_muscle_activity(
            [_row("bench", 100, 5, "nicht-ein-datum")], m, now=NOW
        )
        assert out == {}
