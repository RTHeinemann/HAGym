"""Tests for the pure strength-science module (e1RM, zones, Datenlage).

These exercise custom_components.ha_fitness.strength directly — no Home
Assistant runtime needed, so they are fast and deterministic.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import strength


# --------------------------------------------------------------------------- #
# estimate_1rm — convention + formulas
# --------------------------------------------------------------------------- #
class TestEstimate1Rm:
    def test_single_rep_is_measured_1rm(self):
        # reps == 1 => the weight IS the 1RM, no formula overshoot.
        assert strength.estimate_1rm(100.0, 1) == 100.0
        assert strength.estimate_1rm(82.5, 1) == 82.5

    def test_epley_known_value(self):
        # Epley: 100 * (1 + 0.0333 * 5) = 116.65
        assert strength.estimate_1rm(100.0, 5) == pytest.approx(116.65)

    def test_epley_linear_growth(self):
        # More reps => higher e1RM (linear formula).
        assert strength.estimate_1rm(100.0, 10) > strength.estimate_1rm(100.0, 5)

    def test_formula_selection_brzycki(self):
        # Brzycki: 100 / (1.0278 - 0.0278*5) = 112.51...
        val = strength.estimate_1rm(100.0, 5, formula="brzycki")
        assert val == pytest.approx(100.0 / (1.0278 - 0.0278 * 5))

    def test_formula_selection_oconnor(self):
        # O'Connor: 100 * (1 + 0.025 * 5) = 112.5
        assert strength.estimate_1rm(100.0, 5, formula="oconnor") == pytest.approx(112.5)

    def test_formula_selection_lombardi(self):
        # Lombardi: 100 * 5**0.1
        assert strength.estimate_1rm(100.0, 5, formula="lombardi") == pytest.approx(100.0 * 5 ** 0.1)

    def test_all_formulas_produce_sane_values(self):
        for name in strength.E1RM_FORMULAS:
            val = strength.estimate_1rm(100.0, 8, formula=name)
            assert val is not None and math.isfinite(val) and val >= 100.0, name

    def test_unknown_formula_falls_back_to_epley(self):
        assert strength.estimate_1rm(100.0, 5, formula="does_not_exist") == pytest.approx(
            strength.estimate_1rm(100.0, 5, formula="epley")
        )

    def test_invalid_inputs_return_none(self):
        assert strength.estimate_1rm(None, 5) is None
        assert strength.estimate_1rm(100.0, None) is None
        assert strength.estimate_1rm(0, 5) is None
        assert strength.estimate_1rm(-10, 5) is None
        assert strength.estimate_1rm(100.0, 0) is None
        assert strength.estimate_1rm("abc", 5) is None

    def test_high_reps_does_not_explode(self):
        # Division-based formulas must not blow up at extreme rep counts.
        for name in ("brzycki", "lander", "mayhew", "wathan"):
            val = strength.estimate_1rm(100.0, 50, formula=name)
            assert val is not None and math.isfinite(val) and val > 0, name

    def test_e1rm_never_below_weight(self):
        for reps in (1, 2, 3, 5, 10, 20):
            for name in strength.E1RM_FORMULAS:
                val = strength.estimate_1rm(100.0, reps, formula=name)
                assert val >= 100.0, (name, reps)


# --------------------------------------------------------------------------- #
# intensity_zone
# --------------------------------------------------------------------------- #
class TestIntensityZone:
    def test_maximal_strength(self):
        key, label = strength.intensity_zone(90.0)
        assert key == "maximal_strength"
        assert label == "Maximalkraft (1-5 Wdh)"

    def test_boundary_85_goes_to_maximal(self):
        # lo <= pct < hi  =>  85.0 belongs to the >=85 zone.
        assert strength.intensity_zone(85.0)[0] == "maximal_strength"

    def test_hypertrophy(self):
        assert strength.intensity_zone(70.0)[0] == "hypertrophy"

    def test_endurance(self):
        assert strength.intensity_zone(50.0)[0] == "endurance"

    def test_missing_returns_none(self):
        assert strength.intensity_zone(None) == (None, None)

    def test_negative_returns_none(self):
        assert strength.intensity_zone(-5.0) == (None, None)


# --------------------------------------------------------------------------- #
# relative_strength_level
# --------------------------------------------------------------------------- #
class TestRelativeStrengthLevel:
    def test_intermediate(self):
        # 100 kg e1RM at 80 kg bodyweight = 1.25x => intermediate.
        assert strength.relative_strength_level(100.0, 80.0) == "intermediate"

    def test_elite(self):
        assert strength.relative_strength_level(200.0, 80.0) == "elite"

    def test_missing_bodyweight(self):
        assert strength.relative_strength_level(100.0, None) is None

    def test_zero_bodyweight(self):
        assert strength.relative_strength_level(100.0, 0) is None


# --------------------------------------------------------------------------- #
# data_quality_level (Datenlage-Achse)
# --------------------------------------------------------------------------- #
class TestDataQualityLevel:
    def test_level1_when_empty(self):
        assert strength.data_quality_level(0, 0, 0) == 1

    def test_level2_thresholds(self):
        # Meets L2 minimums but not L3.
        assert strength.data_quality_level(4, 8, 30) == 2

    def test_level3_thresholds(self):
        assert strength.data_quality_level(12, 24, 100) == 3

    def test_level3_capped_by_irregularity(self):
        # Meets L3 volume but training is irregular => capped at 2.
        assert strength.data_quality_level(12, 24, 100, regularity_cv=2.0) == 2

    def test_level3_with_good_regularity(self):
        assert strength.data_quality_level(12, 24, 100, regularity_cv=0.5) == 3

    def test_partial_data_stays_level1(self):
        # Long span but too few distinct days => still level 1.
        assert strength.data_quality_level(20, 3, 200) == 1