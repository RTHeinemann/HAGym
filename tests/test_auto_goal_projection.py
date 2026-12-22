"""Tests für Phase 3b — Auto-Ziele in die Projektion einspeisen.

Lucas-Freigabe 21.12.2026 ("Ja mach das", Punkt 4): Die konservativen
Auto-Ziele aus Phase 3a (nächstes Level-Band × KG, e1RM-äquivalent)
werden als Fallback-Ziele in die Projektions-Achse 1 eingespeist —
auch ohne manuell gesetztes Stärke-Ziel projiziert HAGym jetzt
"noch X Trainingseinheiten bis zum nächsten Level".

Vertrag:
- User-Ziel gewinnt immer (goal_source="user"), Auto-Ziel nur als Fallback
  (goal_source="auto")
- Auto-Ziel ist e1RM-äquivalent -> target_reps=1 -> required_e1rm == Ziel
- Keine Auto-Ziele -> Verhalten wie vor Phase 3b (Regression)
- None/<=0 Auto-Ziele werden übersprungen (ehrlich, nicht raten)
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.projection import (
    STATUS_ACHIEVED,
    STATUS_DATA_THIN,
    STATUS_PROJECTED,
    build_user_projections,
)

NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)

DQ = {
    "level": 1,
    "weeks_span": 4.0,
    "distinct_days": 5,
    "total_sets": 25,
    "regularity_cv": 0.5,
}


def _rows(exercise_id: str, weights: list[float], reps: int = 5,
          start_day: int = 1) -> list[dict]:
    """Satzzeilen über aufsteigende Wochen (ab 2026-11-01, 7-Tage-Schritt)."""
    from datetime import timedelta as _td

    base = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc) + _td(days=start_day - 1)
    out = []
    for i, w in enumerate(weights):
        out.append({
            "exercise_id": exercise_id,
            "weight": w,
            "reps": reps,
            "created_at": (base + _td(days=7 * i)).isoformat(),
        })
    return out


def _bundle(**kwargs):
    defaults = dict(
        level=1, pattern=DQ, recent_sets=[], goals={},
        auto_goals=None, exercise_names=None, now=NOW,
    )
    defaults.update(kwargs)
    return build_user_projections(**defaults)


class TestAutoGoalFallback:
    def test_auto_goal_projects_without_user_goal(self):
        rows = _rows("squat", [60, 62, 64, 66, 68, 70])  # 6 Tage / 35 d Spanne (H6-Gate)
        result = _bundle(recent_sets=rows, goals={}, auto_goals={"squat": 100.0})
        proj = result["strength_goals"]["squat"]
        assert proj["goal_source"] == "auto"
        assert proj["status"] == STATUS_PROJECTED
        # Auto-Ziel ist e1RM-äquivalent: target_reps=1 -> required == Ziel.
        assert proj["required_e1rm"] == pytest.approx(100.0)
        assert proj["target_weight"] == pytest.approx(100.0)
        assert isinstance(proj["sessions_until_goal"], int)
        assert proj["sessions_until_goal"] >= 1

    def test_user_goal_wins_over_auto_goal(self):
        rows = _rows("squat", [60, 62, 64, 66, 68, 70])  # 6 Tage / 35 d Spanne (H6-Gate)
        goals = {"squat": {"target_weight": 80, "target_reps": 5}}
        result = _bundle(recent_sets=rows, goals=goals, auto_goals={"squat": 100.0})
        proj = result["strength_goals"]["squat"]
        assert proj["goal_source"] == "user"
        assert proj["target_weight"] == pytest.approx(80.0)

    def test_no_auto_goals_unchanged(self):
        # Regression: ohne Auto-Ziele bleibt das Verhalten wie vor Phase 3b.
        rows = _rows("squat", [60, 62, 64])
        result = _bundle(recent_sets=rows, goals={}, auto_goals=None)
        assert result["strength_goals"] == {}

    def test_thin_history_gives_data_thin_not_a_number(self):
        rows = _rows("squat", [60], start_day=1)
        result = _bundle(recent_sets=rows, goals={}, auto_goals={"squat": 100.0})
        proj = result["strength_goals"]["squat"]
        assert proj["status"] == STATUS_DATA_THIN
        assert proj["goal_source"] == "auto"
        assert proj["sessions_until_goal"] is None

    def test_none_and_nonpositive_auto_goals_skipped(self):
        rows = _rows("squat", [60, 62, 64, 66, 68, 70])  # 6 Tage / 35 d Spanne (H6-Gate)
        result = _bundle(recent_sets=rows, goals={}, auto_goals={"squat": None})
        assert result["strength_goals"] == {}
        result2 = _bundle(recent_sets=rows, goals={}, auto_goals={"squat": 0})
        assert result2["strength_goals"] == {}

    def test_multiple_patterns_each_get_their_fallback(self):
        rows = _rows("squat", [60, 62, 64, 66, 68, 70])  # 6 Tage / 35 d Spanne (H6-Gate)
        rows += _rows("deadlift", [80, 82, 84, 86, 88], start_day=2)
        result = _bundle(
            recent_sets=rows, goals={},
            auto_goals={"squat": 100.0, "deadlift": 120.0},
        )
        assert set(result["strength_goals"]) == {"squat", "deadlift"}
        assert result["strength_goals"]["squat"]["goal_source"] == "auto"
        assert result["strength_goals"]["deadlift"]["goal_source"] == "auto"

    def test_achieved_auto_goal_reports_zero(self):
        # Aktuelles e1RM (68×5 Epley ≈ 79) liegt über dem Auto-Ziel 50.
        rows = _rows("squat", [60, 62, 64, 66, 68, 70])  # 6 Tage / 35 d Spanne (H6-Gate)
        result = _bundle(recent_sets=rows, goals={}, auto_goals={"squat": 50.0})
        proj = result["strength_goals"]["squat"]
        assert proj["status"] == STATUS_ACHIEVED
        assert proj["sessions_until_goal"] == 0

    def test_auto_goal_without_history_is_honest(self):
        # Keine.rows der Übung -> keine Zahl, ehrliche Message.
        result = _bundle(recent_sets=[], goals={}, auto_goals={"squat": 100.0})
        proj = result["strength_goals"]["squat"]
        assert proj["goal_source"] == "auto"
        assert proj["current_e1rm"] is None
        assert proj["sessions_until_goal"] is None
        assert "Historie" in proj["message_de"] or "keine" in proj["message_de"].lower()