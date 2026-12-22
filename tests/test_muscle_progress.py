"""Tests für Phase 3c — Muskelgruppen-Fortschritt (A: Ratio, B: Trend).

Lucas-Freigabe 21.12.2026 ("Perfekt mach A und B"):
A) relative Stärke-Ratio = e1RM / Körpergewicht (Headline = PRIMARY-Mappings)
B) intra-indueller Trend = % e1RM-Änderung gegen das Maximum vor dem
   aktuellen Fenster, über die M:N-Gewichte auf die Gruppe aggregiert.

Vertrag (ehrlich, nicht raten):
- Kein Körpergewicht -> ratio None, Trend läuft trotzdem (e1RM-basiert)
- < 3 Trainingstage oder < 14 Tage Spanne -> trend None (mit trend_reason)
- Gruppe ohne Daten fehlt im Bundle; ungemappte Übungen werden ignoriert
- reps=1 => Messwert (estimate_1rm-Konvention), keine Epley-Extrapolation
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.muscle_progress import (
    DEFAULT_MIN_RECENT_SETS,
    DEFAULT_WINDOW_DAYS,
    build_user_muscle_progress,
)

NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
# Fenster 28 Tage -> Cutoff = 2026-11-23T12:00 UTC.
BASELINE_DAY = "2026-11-10T10:00:00+00:00"  # vor Cutoff
RECENT_DAY = "2026-12-10T10:00:00+00:00"  # nach Cutoff


def _row(exercise_id: str, weight, reps: int, created_at: str) -> dict:
    return {
        "exercise_id": exercise_id,
        "weight": weight,
        "reps": reps,
        "created_at": created_at,
    }


def _map(*entries) -> dict:
    """Baut eine exercise_id -> mappings Map aus (mg_id, role, wf)-Tupel."""
    out: dict = {}
    for exercise_id, mappings in entries:
        out[exercise_id] = [
            {"muscle_group_id": mg_id, "role": role, "weight_factor": wf}
            for mg_id, role, wf in mappings
        ]
    return out


class TestBasics:
    def test_empty_inputs(self):
        assert build_user_muscle_progress([], {}, 80.0) == {}
        assert build_user_muscle_progress([_row("x", 10, 5, RECENT_DAY)], {}, 80.0) == {}
        assert build_user_muscle_progress([], _map(("x", (("biceps", "primary", 1.0),))), 80.0) == {}

    def test_unmapped_exercise_ignored(self):
        rows = [_row("unknown_ex", 100, 1, RECENT_DAY)]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        assert build_user_muscle_progress(rows, muscle_map, 80.0) == {}

    def test_group_without_data_absent(self):
        rows = [_row("bicep_curl", 40, 1, RECENT_DAY)]
        muscle_map = _map(
            ("bicep_curl", (("biceps", "primary", 1.0),)),
            ("pull_ups", (("back", "primary", 1.0),)),
        )
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        assert set(bundle) == {"biceps"}

    def test_reps1_is_measured_1rm(self):
        rows = [_row("bicep_curl", 42.0, 1, RECENT_DAY)]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        ex = bundle["biceps"]["exercises"][0]
        assert ex["e1rm_current"] == pytest.approx(42.0)


class TestRatioA:
    def test_ratio_primary_headline(self):
        # Headline-Ratio kommt NUR aus PRIMARY-Mappings: pull_ups ist
        # secondary (höhere Ratio) und darf die Headline nicht ersetzen.
        rows = [
            _row("bicep_curl", 40.0, 1, RECENT_DAY),
            _row("pull_ups", 76.8, 1, RECENT_DAY),
        ]
        muscle_map = _map(
            ("bicep_curl", (("biceps", "primary", 1.0),)),
            ("pull_ups", (("biceps", "secondary", 0.5),)),
        )
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        assert bundle["biceps"]["ratio"] == pytest.approx(0.5)  # 40/80
        assert bundle["biceps"]["ratio_basis"] == "primary"
        # Beide Übungen tauchen im Breakdown auf.
        ids = {entry["exercise_id"] for entry in bundle["biceps"]["exercises"]}
        assert ids == {"bicep_curl", "pull_ups"}

    def test_ratio_secondary_fallback_flagged(self):
        rows = [_row("pull_ups", 80.0, 1, RECENT_DAY)]
        muscle_map = _map(("pull_ups", (("biceps", "secondary", 0.5),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        assert bundle["biceps"]["ratio"] == pytest.approx(1.0)  # 80/80
        assert bundle["biceps"]["ratio_basis"] == "secondary_fallback"

    def test_ratio_none_without_bodyweight(self):
        rows = [_row("bicep_curl", 40.0, 1, RECENT_DAY)]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, None)
        assert bundle["biceps"]["ratio"] is None
        assert bundle["biceps"]["ratio_basis"] is None
        # e1RM_current bleibt trotzdem da (Trend-Achse B funktioniert).
        assert bundle["biceps"]["e1rm_current"] == pytest.approx(40.0)

    def test_ratio_uses_lifetime_best(self):
        # Ratio nutzt das lifetime-max e1RM, nicht nur das Fenster-Max.
        rows = [
            _row("bicep_curl", 50.0, 1, BASELINE_DAY),
            _row("bicep_curl", 30.0, 1, RECENT_DAY),
        ]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        assert bundle["biceps"]["ratio"] == pytest.approx(round(50.0 / 80.0, 3))

    def test_e1rm_current_follows_ratio_basis(self):
        # e1rm_current folgt der Ratio-Basis: mit PRIMARY-Mapping == PRIMARY-max,
        # damit ratio == e1rm_current / KG exakt gilt (keine Rechenueerraschen fuer Lucas).
        rows = [
            _row("bicep_curl", 40.0, 1, RECENT_DAY),   # primary
            _row("pull_ups", 76.8, 1, RECENT_DAY),     # secondary, hoeheres e1RM
        ]
        muscle_map = _map(
            ("bicep_curl", (("biceps", "primary", 1.0),)),
            ("pull_ups", (("biceps", "secondary", 0.5),)),
        )
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        assert bundle["biceps"]["ratio_basis"] == "primary"
        assert bundle["biceps"]["e1rm_current"] == pytest.approx(40.0)
        assert bundle["biceps"]["ratio"] * 80.0 == pytest.approx(40.0, abs=0.05)
        # Breakdown zeigt trotzdem beide Uebungen mit ihren e1RM-Werten.
        by_id = {entry["exercise_id"]: entry for entry in bundle["biceps"]["exercises"]}
        assert by_id["pull_ups"]["e1rm_current"] == pytest.approx(76.8)


class TestTrendB:
    """H5 (22.12.2026): Theil-Sen ueber taegliche Best-e1RM statt Max-vs-Max.

    Gating: >= 3 Trainingstage UND >= 14 Tage Spanne, sonst None mit
    trend_reason (insufficient_days / insufficient_span).
    """

    def _ramp_rows(self, start_w: float, end_w: float, days: int = 30,
                   exercise_id: str = "bicep_curl") -> list[dict]:
        """Linearer Anstieg: start_w -> end_w ueber `days` Tage (reps=1).
        Default 30 Tage: Spanne 29 >= H6-Gate (6 Tage / 28 d)."""
        rows = []
        for i in range(days):
            w = start_w + (end_w - start_w) * (i / (days - 1)) if days > 1 else start_w
            rows.append(_row(exercise_id, round(w, 1), 1, f"2026-11-{1 + i:02d}T10:00:00+00:00"))
        return rows

    def test_trend_positive_linear_ramp(self):
        rows = self._ramp_rows(100.0, 110.0)  # +10 % ueber 29 Tage Spanne
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] == pytest.approx(10.0, abs=1.0)
        assert bundle["biceps"]["trend_exercises"] == 1
        assert bundle["biceps"]["trend_reason"] is None
        assert bundle["biceps"]["trend_confidence"] is not None
        assert 0.0 <= bundle["biceps"]["trend_confidence"] <= 1.0

    def test_trend_negative_detraining(self):
        rows = self._ramp_rows(110.0, 100.0)
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] == pytest.approx(-10.0, abs=1.0)

    def test_trend_gated_insufficient_span(self):
        rows = self._ramp_rows(100.0, 110.0, days=6)  # 6 Tage, aber Spanne nur 5 d (< 28)
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] is None
        assert bundle["biceps"]["trend_reason"] == "insufficient_span"

    def test_trend_gated_insufficient_days(self):
        rows = [
            _row("bicep_curl", 100.0, 1, "2026-11-01T10:00:00+00:00"),
            _row("bicep_curl", 110.0, 1, "2026-11-20T10:00:00+00:00"),
        ]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] is None
        assert bundle["biceps"]["trend_reason"] == "insufficient_days"

    def test_trend_robust_to_single_outlier(self):
        # Sauberer Anstieg 100 -> 106, ein Ausreisser-Tag mit 140 kg:
        # Max-vs-Max wuerde +40 % melden; Theil-Sen bleibt bei ~+6 %.
        rows = self._ramp_rows(100.0, 106.0, days=30)
        rows.append(_row("bicep_curl", 140.0, 1, "2026-11-08T10:00:00+00:00"))
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] == pytest.approx(6.0, abs=1.5)

    def test_trend_plateau(self):
        rows = self._ramp_rows(100.0, 100.0)
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] == pytest.approx(0.0, abs=0.5)

    def test_weighted_trend_aggregation(self):
        # Uebung A (wf 1.0): +10 %; Uebung B (wf 0.5): -10 %
        # gewichteter Mittelwert = (10*1.0 + -10*0.5) / 1.5 = 3.3
        rows = self._ramp_rows(100.0, 110.0, exercise_id="bicep_curl")
        rows += self._ramp_rows(110.0, 100.0, exercise_id="preacher_curl")
        muscle_map = _map(
            ("bicep_curl", (("biceps", "primary", 1.0),)),
            ("preacher_curl", (("biceps", "secondary", 0.5),)),
        )
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] == pytest.approx(3.3, abs=1.5)
        assert bundle["biceps"]["trend_exercises"] == 2

    def test_trend_none_still_counts_recent(self):
        rows = [_row("bicep_curl", 100.0, 1, RECENT_DAY) for _ in range(3)]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0, now=NOW)
        assert bundle["biceps"]["trend_pct"] is None
        assert bundle["biceps"]["trend_reason"] == "insufficient_days"

class TestMeta:
    def test_training_days_counts_distinct_recent_days(self):
        rows = [
            _row("bicep_curl", 100.0, 1, "2026-12-10T10:00:00+00:00"),
            _row("bicep_curl", 100.0, 1, "2026-12-10T18:00:00+00:00"),
            _row("bicep_curl", 100.0, 1, "2026-12-11T10:00:00+00:00"),
            _row("bicep_curl", 100.0, 1, "2026-11-01T10:00:00+00:00"),  # aus Fenster
        ]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        assert bundle["biceps"]["training_days"] == 2

    def test_created_at_formats_equivalent(self):
        z = _row("bicep_curl", 100.0, 1, "2026-12-10T10:00:00Z")
        off = _row("bicep_curl", 100.0, 1, "2026-12-10T10:00:00+00:00")
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        b1 = build_user_muscle_progress([z], muscle_map, 80.0)
        b2 = build_user_muscle_progress([off], muscle_map, 80.0)
        assert b1["biceps"]["recent_sets"] == b2["biceps"]["recent_sets"] == 1

    def test_group_names_and_exercise_names(self):
        rows = [_row("bicep_curl", 40.0, 1, RECENT_DAY)]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(
            rows,
            muscle_map,
            80.0,
            exercise_names={"bicep_curl": "Bizeps-Curls"},
            group_names={"biceps": "Bizeps"},
        )
        assert bundle["biceps"]["name"] == "Bizeps"
        assert bundle["biceps"]["exercises"][0]["name"] == "Bizeps-Curls"

    def test_breakdown_shape(self):
        rows = [_row("bicep_curl", 100.0, 1, RECENT_DAY)]
        muscle_map = _map(("bicep_curl", (("biceps", "primary", 1.0),)))
        bundle = build_user_muscle_progress(rows, muscle_map, 80.0)
        entry = bundle["biceps"]["exercises"][0]
        assert set(entry) == {
            "exercise_id", "name", "role", "weight_factor",
            "e1rm_current", "e1rm_baseline", "trend_pct", "trend_confidence",
            "trend_reason", "trend_days", "trend_span_days",
            "recent_sets", "total_sets",
        }

    def test_defaults_exposed(self):
        assert DEFAULT_WINDOW_DAYS == 28
        assert DEFAULT_MIN_RECENT_SETS == 6  # H6-Gate: 6 Tage / 28 d
