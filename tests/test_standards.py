"""Tests for standards.py — Phase 3a scientific strength norms + classification.

Covers:
- normalize_sex aliases (m/f + German/English spellings, garbage -> None)
- age_band boundaries (11 -> None; 12/17, 18/35, 36/59, 60/79, 80+ edges)
- deciles_for: full published grids (spot-checked vs JSAMS 2024), sparse
  cell interpolation (squat m 12-17/36-59/60-79/80+), unknown -> None
- Data integrity: every grid/anchor cell is strictly monotone increasing
- estimate_percentile: exact decile hits, interpolation, tail extrapolation
- percentile_to_level band edges (19.9/20, 39.9/40, 69.9/70, 89.9/90)
- level_band_lower_edge + invalid level
- classify_strength: every honest-None gating path + real classifications
  (level 1 conservative auto-goal, Elite has no next goal, interpolated flag)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import standards as std
from custom_components.ha_fitness.standards import (
    AGE_BANDS,
    CLASSIFIABLE_PATTERNS,
    LEVEL_BAND_EDGES,
    LEVEL_LABELS,
    age_band,
    classify_strength,
    deciles_for,
    estimate_percentile,
    is_sparse_cell,
    level_band_lower_edge,
    normalize_sex,
    percentile_to_level,
)


class TestNormalizeSex:
    @pytest.mark.parametrize("raw", ["m", "M", "male", "männlich", "maennlich", " m "])
    def test_male_variants(self, raw):
        assert normalize_sex(raw) == "m"

    @pytest.mark.parametrize("raw", ["f", "F", "female", "weiblich", "w", " Frau "])
    def test_female_variants(self, raw):
        assert normalize_sex(raw) == "f"

    @pytest.mark.parametrize("raw", [None, "", "  ", "divers", "x", 42])
    def test_unknown_is_none(self, raw):
        assert normalize_sex(raw) is None


class TestAgeBand:
    @pytest.mark.parametrize("age", [None, 0, 5, 11])
    def test_below_12_is_none(self, age):
        assert age_band(age) is None

    @pytest.mark.parametrize(
        "age,band",
        [
            (12, "12_17"),
            (17, "12_17"),
            (18, "18_35"),
            (35, "18_35"),
            (36, "36_59"),
            (59, "36_59"),
            (60, "60_79"),
            (79, "60_79"),
            (80, "80_plus"),
            (105, "80_plus"),
        ],
    )
    def test_bands(self, age, band):
        assert age_band(age) == band

    def test_bands_are_contiguous_and_ordered(self):
        ages = [age for _, lo, hi in AGE_BANDS for age in (lo, hi if hi else 200)]
        assert ages == sorted(ages)


class TestDeciles:
    def test_full_grid_squat_f_18_35(self):
        # JSAMS 2024 Table 3 (females), 18-35: P10..P90
        assert deciles_for("squat", "f", "18_35") == (
            1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26,
        )

    def test_full_grid_deadlift_m_18_35(self):
        # JSAMS 2024 Table 4 (males), 18-35: P90 = 3.25 (abstract-checked)
        assert deciles_for("deadlift", "m", "18_35")[-1] == 3.25

    def test_sparse_cell_interpolation(self):
        # squat/m/12-17: anchors P10=1.32, P50=1.92, P90=2.50 (published).
        # Middle deciles are piecewise-linear between the anchors.
        dec = deciles_for("squat", "m", "12_17")
        assert dec is not None
        assert dec[0] == pytest.approx(1.32)   # P10 anchor exact
        assert dec[4] == pytest.approx(1.92)  # P50 anchor exact
        assert dec[8] == pytest.approx(2.50)  # P90 anchor exact
        # P20 = 1.32 + (1.92-1.32) * 10/40 = 1.47
        assert dec[1] == pytest.approx(1.47)
        # P40 = 1.32 + 0.60 * 30/40 = 1.77
        assert dec[3] == pytest.approx(1.77)
        # P60 = 1.92 + (2.50-1.92) * 10/40 = 2.065
        assert dec[5] == pytest.approx(2.065)
        assert dec == tuple(sorted(dec))  # monotone

    def test_is_sparse_cell_flag(self):
        assert is_sparse_cell("squat", "m", "12_17") is True
        assert is_sparse_cell("squat", "m", "18_35") is False
        assert is_sparse_cell("bench_press", "f", "18_35") is False

    def test_unknown_combinations_are_none(self):
        assert deciles_for("gibt_es_nicht", "m", "18_35") is None
        assert deciles_for("squat", "x", "18_35") is None
        assert deciles_for("squat", "m", "gibt_es_nicht") is None

    def test_all_published_grids_strictly_monotone(self):
        for key, grid in std._FULL_GRID.items():
            assert len(grid) == 9, key
            assert all(a < b for a, b in zip(grid, grid[1:])), key

    def test_all_sparse_anchors_strictly_monotone(self):
        for key, anchors in std._SPARSE_ANCHORS.items():
            assert len(anchors) == 3, key
            assert all(a < b for a, b in zip(anchors, anchors[1:])), key

    def test_sparse_cells_only_squat_males(self):
        # Honesty check: only the four documented sparse cells exist.
        assert set(std._SPARSE_ANCHORS) == {
            ("squat", "m", "12_17"),
            ("squat", "m", "36_59"),
            ("squat", "m", "60_79"),
            ("squat", "m", "80_plus"),
        }

    def test_classifiable_patterns_are_exact_yaml_ids(self):
        assert CLASSIFIABLE_PATTERNS == frozenset(
            {"squat", "bench_press", "deadlift"}
        )


class TestEstimatePercentile:
    def test_exact_decile_hit(self):
        dec = (1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26)
        assert estimate_percentile(1.23, dec) == pytest.approx(10.0)
        assert estimate_percentile(2.26, dec) == pytest.approx(90.0)

    def test_interpolation_between_deciles(self):
        dec = (1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26)
        # Halfway between P10 (1.23) and P20 (1.40) -> 15th percentile.
        assert estimate_percentile(1.315, dec) == pytest.approx(15.0)

    def test_extrapolation_below_p10(self):
        dec = (1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26)
        assert estimate_percentile(1.0, dec) < 10.0

    def test_extrapolation_above_p90(self):
        dec = (1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26)
        assert estimate_percentile(2.50, dec) > 90.0

    def test_monotone_increasing(self):
        dec = (1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26)
        values = [estimate_percentile(0.5 + 0.1 * i, dec) for i in range(40)]
        assert values == sorted(values)

    def test_invalid_deciles_raise(self):
        with pytest.raises(ValueError):
            estimate_percentile(1.0, (1.0, 2.0))


class TestPercentileToLevel:
    @pytest.mark.parametrize(
        "pct,level",
        [
            (0.0, 1),
            (19.9, 1),
            (20.0, 2),
            (39.9, 2),
            (40.0, 3),
            (69.9, 3),
            (70.0, 4),
            (89.9, 4),
            (90.0, 5),
            (120.0, 5),
        ],
    )
    def test_band_edges(self, pct, level):
        assert percentile_to_level(pct) == level

    def test_level_labels(self):
        assert LEVEL_LABELS == {
            1: "Einsteiger",
            2: "Novize",
            3: "Fortgeschritten",
            4: "Stark",
            5: "Elite",
        }

    @pytest.mark.parametrize("level", [0, 6, -1])
    def test_invalid_level_raises(self, level):
        with pytest.raises(ValueError):
            level_band_lower_edge(level)

    def test_band_lower_edges(self):
        assert [level_band_lower_edge(l) for l in range(1, 6)] == [0, 20, 40, 70, 90]
        assert LEVEL_BAND_EDGES == (0, 20, 40, 70, 90)


class TestClassifyStrength:
    def test_unknown_pattern_is_none(self):
        assert classify_strength("bicep_curl", "m", 1992, 50.0, 76.8, 2026) is None

    def test_unknown_sex_is_none(self):
        assert classify_strength("squat", "divers", 1992, 50.0, 76.8, 2026) is None

    def test_age_below_12_is_none(self):
        assert classify_strength("squat", "m", 2026 - 11, 50.0, 76.8, 2026) is None

    def test_missing_birth_year_is_none(self):
        assert classify_strength("squat", "m", None, 50.0, 76.8, 2026) is None

    def test_missing_e1rm_is_none(self):
        assert classify_strength("squat", "m", 1992, None, 76.8, 2026) is None
        assert classify_strength("squat", "m", 1992, 0, 76.8, 2026) is None

    def test_missing_bodyweight_is_none(self):
        assert classify_strength("squat", "m", 1992, 50.0, None, 2026) is None
        assert classify_strength("squat", "m", 1992, 50.0, 0, 2026) is None

    def test_lucas_case_level1_conservative_goal(self):
        # Lucas: m, born 1992, ref 2026 -> age 34 -> band 18-35 (males).
        # e1RM 100 kg @ 76.8 kg -> ratio 1.302, below P10 (1.75) -> level 1.
        # Conservative auto-goal = lower edge of next band (P20 = 1.93 x BW).
        res = classify_strength("squat", "m", 1992, 100.0, 76.8, 2026)
        assert res is not None
        assert res.sex == "m"
        assert res.age_band == "18_35"
        assert res.level == 1
        assert res.level_label == "Einsteiger"
        assert res.percentile < 10.0
        assert res.next_level == 2
        assert res.next_level_ratio == pytest.approx(1.93)
        assert res.next_level_weight == pytest.approx(1.93 * 76.8, abs=0.01)
        assert res.interpolated is False  # 18-35 males = full grid

    def test_elite_has_no_next_goal(self):
        # Ratio far above P90 -> level 5, no next level, no goal.
        res = classify_strength("squat", "m", 1992, 300.0, 76.8, 2026)
        assert res is not None
        assert res.level == 5
        assert res.next_level is None
        assert res.next_level_ratio is None
        assert res.next_level_weight is None

    def test_band_edges_via_ratio(self):
        # Bench press, female 18-35: deciles P10..P90. Bodyweight 1.0 kg so
        # the e1RM value IS the ratio (no float division drift).
        dec = deciles_for("bench_press", "f", "18_35")
        assert dec is not None
        # ratio exactly at P20 cut-point -> level 2
        res = classify_strength("bench_press", "f", 2026 - 25, dec[1], 1.0, 2026)
        assert res is not None and res.level == 2
        # ratio exactly at P40 -> level 3
        res = classify_strength("bench_press", "f", 2026 - 25, dec[3], 1.0, 2026)
        assert res is not None and res.level == 3
        # ratio exactly at P70 -> level 4
        res = classify_strength("bench_press", "f", 2026 - 25, dec[6], 1.0, 2026)
        assert res is not None and res.level == 4
        # ratio exactly at P90 -> level 5
        res = classify_strength("bench_press", "f", 2026 - 25, dec[8], 1.0, 2026)
        assert res is not None and res.level == 5

    def test_sparse_cell_flagged_interpolated(self):
        # squat/males/12-17 is a sparse cell -> interpolated deciles.
        res = classify_strength("squat", "m", 2026 - 15, 40.0, 50.0, 2026)
        assert res is not None
        assert res.age_band == "12_17"
        assert res.interpolated is True

    def test_default_ref_year_is_now(self):
        # Without ref_year the classification still works (uses current year).
        res = classify_strength("squat", "m", 1992, 100.0, 76.8)
        assert res is not None
        assert res.level >= 1
