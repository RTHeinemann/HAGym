"""Tests for auto_goals.py — Phase 3a conservative auto-goals + milestones.

Covers:
- build_user_strength_levels: no profile -> {} (honest), missing e1RM -> {},
  full bundle for the three big lifts, age < 12 -> {}, unknown sex -> {},
  partial e1RM only yields the classifiable patterns
- bundle shape: level/level_label/percentile/next_goal_weight_kg/milestones/
  caveat/interpolated
- build_milestones: cut-points from the next level's lower edge up to P90,
  level boundaries flagged, Elite -> [] (no headroom claim above P90)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.auto_goals import (
    build_milestones,
    build_pattern_bundle,
    build_user_strength_levels,
)
from custom_components.ha_fitness.standards import deciles_for

PROFILE_M = {"sex": "m", "birth_year": 1992}  # age 34 in ref year 2026
REF = 2026


class TestBuildUserStrengthLevels:
    def test_no_profile_is_empty(self):
        assert build_user_strength_levels(None, {"squat": 100.0}, 76.8, REF) == {}

    def test_profile_without_e1rm_is_empty(self):
        assert build_user_strength_levels(PROFILE_M, {}, 76.8, REF) == {}

    def test_full_bundle_three_patterns(self):
        e1rm = {"squat": 100.0, "bench_press": 60.0, "deadlift": 120.0}
        bundle = build_user_strength_levels(PROFILE_M, e1rm, 76.8, REF)
        assert set(bundle) == {"squat", "bench_press", "deadlift"}
        for pattern, b in bundle.items():
            assert b["pattern"] == pattern
            assert 1 <= b["level"] <= 5
            assert b["level_label"]
            assert b["bodyweight_kg"] == 76.8
            assert b["e1rm_kg"] == e1rm[pattern]
            assert b["caveat"]  # reference-population caveat always present
            assert isinstance(b["milestones"], list)

    def test_age_below_12_is_empty(self):
        profile = {"sex": "m", "birth_year": REF - 11}
        assert build_user_strength_levels(profile, {"squat": 100.0}, 76.8, REF) == {}

    def test_unknown_sex_is_empty(self):
        profile = {"sex": "divers", "birth_year": 1992}
        assert build_user_strength_levels(profile, {"squat": 100.0}, 76.8, REF) == {}

    def test_partial_e1rm_only_classifiable_patterns(self):
        # Only squat has data -> only squat gets a bundle.
        bundle = build_user_strength_levels(PROFILE_M, {"squat": 100.0}, 76.8, REF)
        assert set(bundle) == {"squat"}

    def test_no_bodyweight_is_empty(self):
        e1rm = {"squat": 100.0, "bench_press": 60.0, "deadlift": 120.0}
        assert build_user_strength_levels(PROFILE_M, e1rm, None, REF) == {}


class TestBuildPatternBundle:
    def test_level1_conservative_goal_is_p20_weight(self):
        # squat/m/18-35: P20 cut-point = 1.93 x bodyweight.
        bundle = build_pattern_bundle("squat", PROFILE_M, 100.0, 76.8, REF)
        assert bundle is not None
        assert bundle["level"] == 1
        assert bundle["next_level"] == 2
        assert bundle["next_goal_weight_kg"] == pytest.approx(1.93 * 76.8, abs=0.05)
        assert bundle["next_level_ratio"] == pytest.approx(1.93)

    def test_elite_bundle_has_no_goal(self):
        bundle = build_pattern_bundle("squat", PROFILE_M, 300.0, 76.8, REF)
        assert bundle is not None
        assert bundle["level"] == 5
        assert bundle["next_level"] is None
        assert bundle["next_goal_weight_kg"] is None
        assert bundle["milestones"] == []

    def test_no_profile_is_none(self):
        assert build_pattern_bundle("squat", None, 100.0, 76.8, REF) is None

    def test_unknown_pattern_is_none(self):
        assert build_pattern_bundle("bicep_curl", PROFILE_M, 100.0, 76.8, REF) is None


class TestBuildMilestones:
    def test_level1_milestones_from_p20(self):
        dec = deciles_for("squat", "m", "18_35")
        assert dec is not None
        ms = build_milestones(1, dec, 76.8)
        pcts = [m["percentile"] for m in ms]
        assert pcts == [20, 30, 40, 50, 60, 70, 80, 90]
        boundaries = {m["percentile"] for m in ms if m["is_level_boundary"]}
        assert boundaries == {20, 40, 70, 90}
        for m in ms:
            assert m["weight_kg"] == pytest.approx(m["ratio"] * 76.8, abs=0.05)

    def test_level4_milestones_only_p90(self):
        # Level 4 (band 70-90): the only future level boundary is P90 (Elite).
        # P70/P80 lie at/below the current band edge -> not future milestones.
        dec = deciles_for("squat", "m", "18_35")
        assert dec is not None
        ms = build_milestones(4, dec, 76.8)
        assert [m["percentile"] for m in ms] == [90]
        assert {m["percentile"] for m in ms if m["is_level_boundary"]} == {90}

    def test_level5_has_no_milestones(self):
        dec = deciles_for("squat", "m", "18_35")
        assert dec is not None
        assert build_milestones(5, dec, 76.8) == []
