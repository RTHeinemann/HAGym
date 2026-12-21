"""Phase 3a: Scientific strength standards + level classification (pure functions).

NO Home Assistant imports here — pure stdlib only, so the math is unit-testable
and reusable (same pattern as strength.py / coaching.py / projection.py).

Norm backbone
=============
van den Hoek DJ, Beaumont PL, van den Hoek AK, et al. "Normative data for the
squat, bench press and deadlift exercises in powerlifting: data from 809,986
competition entries." Journal of Science and Medicine in Sport 2024;27(10):
734-742. doi:10.1016/j.jsams.2024.07.005 (CC BY 4.0).

- 809,986 drug-tested, unequipped powerlifting competition entries
  (571,650 male / 238,336 female), competitions 1968-2022.
- Relative strength = best lift / bodyweight, published as deciles P10..P90
  by UN age band and sex. Age bands: 12-17 / 18-35 / 36-59 / 60-79 / 80+.

Design decisions (Lucas, 21.12.2026)
====================================
- 5 level bands derived from percentile bands: <20 / 20-40 / 40-70 / 70-90 /
  >=90  ->  1 Einsteiger / 2 Novize / 3 Fortgeschritten / 4 Stark / 5 Elite
- Conservative auto-goal: the LOWER edge of the next level's percentile band.
- Only the three big lifts with published norms are classified (strict
  ``CLASSIFIABLE_PATTERNS`` = exact exercise_db ids). Every other exercise
  honestly stays unclassified — we do not invent norms.
- Age < 12 or unknown sex -> no classification (JSAMS norms start at 12).

Honest caveats (MUST be surfaced in sensor attributes and the card)
===================================================================
- Reference population = drug-tested competitive powerlifting audience,
  NOT the general gym population. The study authors themselves note their
  values are unlikely to match people who don't train for strength.
- Sparse cells: for squat/males in the bands 12-17, 36-59, 60-79 and 80+
  only the P10/P50/P90 anchors were accessible from open sources; the
  intermediate deciles (P20..P80) are DERIVED by documented piecewise-linear
  interpolation (see ``_interp_sparse``). Cells flagged ``interpolated=True``.
- One known paper artifact: the deadlift/males/18-35 70th-percentile 95%-CI
  upper bound in Table 4 breaks monotonicity (typo/snippet artifact); we use
  cut-points only, which are monotone in every cell.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

# --- Exercise patterns with published norms (exact exercise_db ids) -----------

CLASSIFIABLE_PATTERNS: frozenset[str] = frozenset({"squat", "bench_press", "deadlift"})

# --- Level bands (percentile -> level) --------------------------------------

# Lower percentile edge (inclusive) for each level 1..5.
LEVEL_BAND_EDGES: tuple[int, ...] = (0, 20, 40, 70, 90)

LEVEL_LABELS: dict[int, str] = {
    1: "Einsteiger",
    2: "Novize",
    3: "Fortgeschritten",
    4: "Stark",
    5: "Elite",
}

# --- UN age bands (JSAMS classification) ------------------------------------

# (band_id, min_age_inclusive, max_age_inclusive); None max = open ended.
AGE_BANDS: tuple[tuple[str, int, int | None], ...] = (
    ("12_17", 12, 17),
    ("18_35", 18, 35),
    ("36_59", 36, 59),
    ("60_79", 60, 79),
    ("80_plus", 80, None),
)

# --- Norm tables -----------------------------------------------------------

# Full decile grids P10..P90 (ratio 1RM/bodyweight), keyed
# (pattern, sex, age_band). Source: JSAMS 2024 Tables 3+4 (CC BY 4.0).
_FULL_GRID: dict[tuple[str, str, str], tuple[float, ...]] = {
    # Squat, females (Table 3: N = 25,787 / 127,378 / 56,986 / 6,191 / 103)
    ("squat", "f", "12_17"): (1.01, 1.15, 1.26, 1.36, 1.45, 1.55, 1.65, 1.77, 1.95),
    ("squat", "f", "18_35"): (1.23, 1.40, 1.52, 1.62, 1.72, 1.82, 1.93, 2.07, 2.26),
    ("squat", "f", "36_59"): (1.01, 1.17, 1.30, 1.41, 1.51, 1.61, 1.73, 1.85, 2.05),
    ("squat", "f", "60_79"): (0.72, 0.87, 0.99, 1.08, 1.17, 1.26, 1.36, 1.48, 1.65),
    ("squat", "f", "80_plus"): (0.29, 0.32, 0.49, 0.55, 0.67, 0.78, 0.90, 0.96, 1.01),
    # Squat, males (Table 4: N = 20,004 / 103,984 / 39,817 / 3,925 / 36).
    # 18-35 full grid via the published deciles (metermy calculator,
    # cross-checked against the paper's abstract); other bands sparse
    # (anchors only — see _SPARSE_ANCHORS).
    ("squat", "m", "18_35"): (1.75, 1.93, 2.06, 2.17, 2.28, 2.38, 2.50, 2.63, 2.83),
    # Bench press, males (Table 4)
    ("bench_press", "m", "12_17"): (0.85, 0.99, 1.09, 1.17, 1.24, 1.32, 1.40, 1.49, 1.63),
    ("bench_press", "m", "18_35"): (1.19, 1.31, 1.40, 1.48, 1.56, 1.63, 1.71, 1.81, 1.96),
    ("bench_press", "m", "36_59"): (1.13, 1.26, 1.36, 1.44, 1.51, 1.59, 1.67, 1.77, 1.92),
    ("bench_press", "m", "60_79"): (0.88, 1.00, 1.09, 1.16, 1.23, 1.30, 1.38, 1.47, 1.60),
    ("bench_press", "m", "80_plus"): (0.61, 0.73, 0.80, 0.86, 0.93, 1.00, 1.10, 1.21, 1.31),
    # Bench press, females (Table 3)
    ("bench_press", "f", "12_17"): (0.56, 0.63, 0.70, 0.75, 0.81, 0.87, 0.94, 1.02, 1.14),
    ("bench_press", "f", "18_35"): (0.67, 0.77, 0.84, 0.90, 0.96, 1.03, 1.10, 1.20, 1.35),
    ("bench_press", "f", "36_59"): (0.62, 0.70, 0.77, 0.84, 0.90, 0.97, 1.04, 1.14, 1.28),
    ("bench_press", "f", "60_79"): (0.49, 0.56, 0.62, 0.67, 0.72, 0.77, 0.85, 0.93, 1.04),
    ("bench_press", "f", "80_plus"): (0.41, 0.43, 0.46, 0.49, 0.55, 0.59, 0.67, 0.74, 0.92),
    # Deadlift, females (Table 3)
    ("deadlift", "f", "12_17"): (1.26, 1.43, 1.55, 1.66, 1.76, 1.87, 1.98, 2.11, 2.30),
    ("deadlift", "f", "18_35"): (1.49, 1.68, 1.82, 1.94, 2.06, 2.17, 2.30, 2.45, 2.66),
    ("deadlift", "f", "36_59"): (1.32, 1.50, 1.64, 1.76, 1.88, 2.00, 2.13, 2.28, 2.51),
    ("deadlift", "f", "60_79"): (1.11, 1.27, 1.39, 1.49, 1.60, 1.71, 1.85, 1.98, 2.19),
    ("deadlift", "f", "80_plus"): (0.61, 0.70, 0.84, 0.97, 1.16, 1.28, 1.47, 1.61, 1.68),
    # Deadlift, males (Table 4)
    ("deadlift", "m", "12_17"): (1.61, 1.85, 2.01, 2.15, 2.28, 2.41, 2.53, 2.69, 2.90),
    ("deadlift", "m", "18_35"): (2.03, 2.24, 2.40, 2.51, 2.63, 2.75, 2.87, 3.03, 3.25),
    ("deadlift", "m", "36_59"): (1.75, 1.95, 2.09, 2.22, 2.34, 2.46, 2.59, 2.75, 2.98),
    ("deadlift", "m", "60_79"): (1.42, 1.61, 1.75, 1.89, 2.02, 2.14, 2.27, 2.44, 2.64),
    ("deadlift", "m", "80_plus"): (0.96, 1.12, 1.24, 1.40, 1.50, 1.63, 1.81, 2.07, 2.30),
}

# Sparse cells: only the P10/P50/P90 anchors were accessible from open
# sources (fitnessnorms.com maps JSAMS deciles onto a 5/25/50/75/95 display;
# their "5th"/"95th" columns ARE the published P10/P90 deciles — verified
# against the paper's Tables 3+4). Intermediate deciles are derived by
# piecewise-linear interpolation between the anchors (_interp_sparse).
_SPARSE_ANCHORS: dict[tuple[str, str, str], tuple[float, float, float]] = {
    # (pattern, sex, band): (P10, P50, P90)
    ("squat", "m", "12_17"): (1.32, 1.92, 2.50),
    ("squat", "m", "36_59"): (1.48, 2.03, 2.58),
    ("squat", "m", "60_79"): (1.04, 1.62, 2.16),
    ("squat", "m", "80_plus"): (0.52, 1.11, 1.72),
}

CAVEAT_REFERENCE_POPULATION = (
    "Referenzpopulation: dropped getestete Wettkampf-Powerlifter "
    "(809.986 Entries, 1968-2022) — NICHT die allgemeine Bevölkerung. "
    "Quelle: van den Hoek et al., JSAMS 2024;27:734-742 "
    "doi:10.1016/j.jsams.2024.07.005 (CC BY 4.0)."
)


@dataclass(frozen=True)
class StrengthLevel:
    """Classification result for one user+pattern (immutable value object)."""

    pattern: str
    sex: str
    age_band: str
    level: int
    level_label: str
    percentile: float
    ratio: float
    e1rm: float
    bodyweight: float
    deciles: tuple[float, ...]
    interpolated: bool
    next_level: int | None
    next_level_ratio: float | None
    next_level_weight: float | None


# --- Sex / age helpers -----------------------------------------------------

_SEX_ALIASES: dict[str, str] = {
    "m": "m", "male": "m", "männlich": "m", "maennlich": "m", "mnnlich": "m",
    "f": "f", "female": "f", "weiblich": "f", "w": "f", "frau": "f",
}


def normalize_sex(value: str | None) -> str | None:
    """Map a user-supplied sex string to 'm'/'f'; None when unknown.

    Accepts the common German/English spellings case-insensitively. Anything
    else stays unclassified (honest: we do not guess).
    """
    if not value:
        return None
    return _SEX_ALIASES.get(str(value).strip().lower())


def age_band(age: int | None) -> str | None:
    """Return the JSAMS/UN age band id for an age in years; None if < 12."""
    if age is None or age < 12:
        return None
    for band_id, lo, hi in AGE_BANDS:
        if age >= lo and (hi is None or age <= hi):
            return band_id
    return None


def _interp_sparse(anchors: tuple[float, float, float], percentile: int) -> float:
    """Piecewise-linear interpolation through the P10/P50/P90 anchors.

    Anchors sit at percentiles 10/50/90. For a target percentile p:
    linear between the two neighbouring anchors (documented approximation —
    the published deciles for those cells were not accessible).
    """
    p10, p50, p90 = anchors
    if percentile <= 50:
        return p10 + (p50 - p10) * (percentile - 10) / 40.0
    return p50 + (p90 - p50) * (percentile - 50) / 40.0


def deciles_for(pattern: str, sex: str, band: str) -> tuple[float, ...] | None:
    """Return the 9 deciles P10..P90 for pattern+sex+band; None if unknown.

    Full-grid cells return the published values. Sparse cells (squat/males
    12-17/36-59/60-79/80+) are completed by documented piecewise-linear
    interpolation between the P10/P50/P90 anchors.
    """
    key = (pattern, sex, band)
    full = _FULL_GRID.get(key)
    if full is not None:
        return full
    anchors = _SPARSE_ANCHORS.get(key)
    if anchors is None:
        return None
    return tuple(
        _interp_sparse(anchors, p) for p in (10, 20, 30, 40, 50, 60, 70, 80, 90)
    )


def is_sparse_cell(pattern: str, sex: str, band: str) -> bool:
    """True when the deciles for this cell are interpolated, not published."""
    return (pattern, sex, band) in _SPARSE_ANCHORS


# --- Percentile / level math ------------------------------------------------


def estimate_percentile(ratio: float, deciles: tuple[float, ...]) -> float:
    """Estimate the percentile of a ratio against the P10..P90 deciles.

    Piecewise-linear interpolation between the decile cut-points; linear
    extrapolation with the end-segment slope below P10 and above P90 (so a
    ratio far below P10 yields < 10 and far above P90 yields > 90 — the level
    bands only care about the 20/40/70/90 edges anyway). Monotone by
    construction.
    """
    if not deciles or len(deciles) != 9:
        raise ValueError("deciles must be a 9-tuple (P10..P90)")
    pcts = (10, 20, 30, 40, 50, 60, 70, 80, 90)
    if ratio <= deciles[0]:
        # Extrapolate below P10 using the P10->P20 segment slope.
        slope = (deciles[1] - deciles[0]) / 10.0
        if slope <= 0:
            return 10.0
        return 10.0 + (ratio - deciles[0]) / slope
    if ratio >= deciles[-1]:
        slope = (deciles[-1] - deciles[-2]) / 10.0
        if slope <= 0:
            return 90.0
        return 90.0 + (ratio - deciles[-1]) / slope
    for i in range(len(pcts) - 1):
        lo_r, hi_r = deciles[i], deciles[i + 1]
        if lo_r <= ratio <= hi_r:
            if hi_r == lo_r:
                return float(pcts[i])
            frac = (ratio - lo_r) / (hi_r - lo_r)
            return pcts[i] + frac * (pcts[i + 1] - pcts[i])
    return 90.0  # pragma: no cover — unreachable for monotone grids


def percentile_to_level(percentile: float) -> int:
    """Map an estimated percentile to the 5-level band (1..5)."""
    if percentile >= 90:
        return 5
    if percentile >= 70:
        return 4
    if percentile >= 40:
        return 3
    if percentile >= 20:
        return 2
    return 1


def level_band_lower_edge(level: int) -> int:
    """Lower percentile edge (inclusive) of a level band: L1->0, L2->20, ..."""
    if level < 1 or level > 5:
        raise ValueError(f"level must be 1..5, got {level}")
    return LEVEL_BAND_EDGES[level - 1]


# --- Main classification ----------------------------------------------------


def classify_strength(
    pattern: str,
    sex: str | None,
    birth_year: int | None,
    e1rm: float | None,
    bodyweight: float | None,
    ref_year: int | None = None,
) -> StrengthLevel | None:
    """Classify one user's strength for one pattern — or None (honest).

    Returns None (no classification) when ANY input is missing:
    - pattern not one of the three big lifts with published norms
    - sex unknown/normalizes to None
    - age < 12 (JSAMS norms start at 12) or birth_year missing
    - e1rm missing/<= 0 (no training data yet)
    - bodyweight missing/<= 0 (norms are relative to bodyweight)
    """
    if pattern not in CLASSIFIABLE_PATTERNS:
        return None
    sex_n = normalize_sex(sex)
    if sex_n is None:
        return None
    if birth_year is None:
        return None
    if ref_year is None:
        ref_year = datetime.now(timezone.utc).year
    age = ref_year - int(birth_year)
    band = age_band(age)
    if band is None:
        return None
    if e1rm is None or float(e1rm) <= 0:
        return None
    if bodyweight is None or float(bodyweight) <= 0:
        return None

    e1rm_f = float(e1rm)
    bw_f = float(bodyweight)
    ratio = e1rm_f / bw_f
    deciles = deciles_for(pattern, sex_n, band)
    if deciles is None:
        return None

    percentile = estimate_percentile(ratio, deciles)
    level = percentile_to_level(percentile)
    next_level = level + 1 if level < 5 else None

    next_ratio: float | None = None
    next_weight: float | None = None
    if next_level is not None:
        # Conservative auto-goal (Lucas): the LOWER edge of the next level's
        # percentile band. For a full grid that is an exact published decile;
        # for sparse cells the interpolated value (flagged).
        edge_pct = level_band_lower_edge(next_level)
        idx = (edge_pct - 10) // 10
        next_ratio = deciles[idx]
        next_weight = next_ratio * bw_f

    return StrengthLevel(
        pattern=pattern,
        sex=sex_n,
        age_band=band,
        level=level,
        level_label=LEVEL_LABELS[level],
        percentile=percentile,
        ratio=ratio,
        e1rm=e1rm_f,
        bodyweight=bw_f,
        deciles=deciles,
        interpolated=is_sparse_cell(pattern, sex_n, band),
        next_level=next_level,
        next_level_ratio=next_ratio,
        next_level_weight=next_weight,
    )
