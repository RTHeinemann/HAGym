"""H1 (22.12.2026): RPE-korrigiertes e1RM + robuste Tages-Aggregation.

Pins:
- RPE 10 == keine Korrektur (Identitaet mit plain Formel).
- RPE < 10 -> effective reps = reps + RIR -> hoeheres e1RM.
- reps <= 1 bleibt Messwert (gesperrte Konvention), auch mit RPE.
- Ungueltiges RPE wird ignoriert (Fallback plain).
- aggregate_e1rms: Median der Top-3, Ausreißer wird geglaettet.
- formula_spread: Epley vs Brzycki, spread_pct >= 0.
"""
import pytest

from custom_components.ha_fitness.strength import (
    aggregate_e1rms,
    estimate_1rm,
    formula_spread,
    rpe_to_rir,
)


def test_rpe_to_rir_mapping():
    assert rpe_to_rir(10) == 0
    assert rpe_to_rir(9) == 1
    assert rpe_to_rir(9.5) == 0  # snaps to 9.5 -> RIR 0.5 -> round -> 0
    assert rpe_to_rir(8) == 2
    assert rpe_to_rir(7) == 3
    assert rpe_to_rir(1) == 9


def test_rpe_to_rir_invalid():
    assert rpe_to_rir(None) is None
    assert rpe_to_rir("x") is None
    assert rpe_to_rir(0) is None


def test_rpe10_is_plain_identity():
    assert estimate_1rm(100, 5, rpe=10) == estimate_1rm(100, 5)
    assert estimate_1rm(100, 5, rpe=10.0) == estimate_1rm(100, 5)


def test_rpe_below_10_raises_e1rm():
    plain = estimate_1rm(100, 5, rpe=10)
    corrected = estimate_1rm(100, 5, rpe=8)
    # 5 + RIR(2) = 7 effective reps -> higher estimate
    assert corrected > plain


def test_rpe_correction_matches_effective_reps():
    # 5 reps at RPE 8 (RIR 2) must equal plain 7 reps.
    assert estimate_1rm(100, 5, rpe=8) == estimate_1rm(100, 7)


def test_single_rep_is_measured_even_with_rpe():
    # Locked convention: reps <= 1 is the measured 1RM, verbatim.
    assert estimate_1rm(140, 1, rpe=8) == 140
    assert estimate_1rm(140, 1) == 140


def test_invalid_rpe_falls_back_to_plain():
    assert estimate_1rm(100, 5, rpe="heavy") == estimate_1rm(100, 5)
    assert estimate_1rm(100, 5, rpe=None) == estimate_1rm(100, 5)


def test_rpe_correction_with_other_formulas():
    assert estimate_1rm(100, 5, formula="brzycki", rpe=8) > estimate_1rm(
        100, 5, formula="brzycki", rpe=10
    )


def test_aggregate_e1rms_median_of_top3():
    # Top-3 = [100, 90, 80] -> median 90 (outlier 70 ignored)
    assert aggregate_e1rms([100, 90, 80, 70]) == 90


def test_aggregate_e1rms_single_outlier_day():
    # One typo set (200) among three sane ones: median of top-3
    # [200, 100, 90] = 100, not 200.
    assert aggregate_e1rms([200, 100, 90, 80]) == 100


def test_aggregate_e1rms_fewer_than_top_n():
    assert aggregate_e1rms([100]) == 100
    assert aggregate_e1rms([100, 90]) == 95.0


def test_aggregate_e1rms_empty_and_invalid():
    assert aggregate_e1rms([]) is None
    assert aggregate_e1rms([None, "x", -5, 0]) is None


def test_formula_spread_shape():
    s = formula_spread(100, 5)
    assert s is not None
    assert s["min"] <= s["max"]
    assert s["spread_pct"] >= 0
    assert formula_spread(None, 5) is None
    assert formula_spread(100, 5, rpe=8) is not None


@pytest.mark.parametrize("w,r", [(60, 8), (120, 3), (80, 12)])
def test_rpe_correction_monotone_in_rpe(w, r):
    vals = [estimate_1rm(w, r, rpe=rpe) for rpe in (10, 9, 8, 7, 6)]
    assert vals == sorted(vals)  # lower RPE -> higher or equal estimate
