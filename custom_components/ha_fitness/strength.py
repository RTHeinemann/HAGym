"""Strength-science helpers for HAGym.

Pure functions only — no Home Assistant imports — so every rule here is
trivially unit-testable and reusable (sensors, services, future coaching).

Two independent axes (see Vault 2-Knowledge/maximalkraft-1rm-wissenschaft.md):

* **Kraft-Achse** — e1RM (estimated one-rep maximum) from weight x reps,
  intensity zones as % of 1RM, relative-strength level vs bodyweight.
* **Datenlage-Achse** — coaching data-basis maturity (level 1/2/3).

Design rules locked with Lucas 20.12.2026:
* A single-rep set (reps == 1) IS the measured 1RM — no formula applied.
* Default estimation formula is Epley; overridable per exercise later.
* Data-basis level is a per-client (global) property, not per exercise.
"""
from __future__ import annotations

import math
from typing import Callable, Optional

# --------------------------------------------------------------------------- #
# e1RM prediction formulas
# --------------------------------------------------------------------------- #
# Each formula takes (weight, reps) with weight > 0 and reps >= 1 and returns
# the estimated 1RM. Formulas with a denominator are guarded: at pathological
# rep counts the denominator can collapse, so we fall back to the linear Epley.


def _epley(w: float, r: int) -> float:
    # 1RM = W * (1 + 0.0333 * R)
    return w * (1.0 + 0.0333 * r)


def _brzycki(w: float, r: int) -> float:
    # 1RM = W / (1.0278 - 0.0278 * R)
    denom = 1.0278 - 0.0278 * r
    if denom <= 0:
        return _epley(w, r)
    return w / denom


def _lombardi(w: float, r: int) -> float:
    # 1RM = W * R^0.1
    return w * (r ** 0.1)


def _mayhew(w: float, r: int) -> float:
    # 1RM = W / ((52.2 + 41.9 * e^(-0.055 * R)) / 100)
    denom = (52.2 + 41.9 * math.exp(-0.055 * r)) / 100.0
    if denom <= 0:
        return _epley(w, r)
    return w / denom


def _wathan(w: float, r: int) -> float:
    # 1RM = W / ((48.8 + 53.8 * e^(-0.075 * R)) / 100)
    denom = (48.8 + 53.8 * math.exp(-0.075 * r)) / 100.0
    if denom <= 0:
        return _epley(w, r)
    return w / denom


def _oconnor(w: float, r: int) -> float:
    # 1RM = W * (1 + 0.025 * R)
    return w * (1.0 + 0.025 * r)


def _lander(w: float, r: int) -> float:
    # 1RM = W / (1.013 - 0.0267123 * R)
    denom = 1.013 - 0.0267123 * r
    if denom <= 0:
        return _epley(w, r)
    return w / denom


def _klw(w: float, r: int) -> float:
    # Cubic fit (KlW): best average error for older adults (PMC11435939).
    val = 0.9883 - 0.0000584 * (r ** 3) + 0.0019 * (r ** 2) + 0.0104 * r
    if val <= 0:
        return _epley(w, r)
    return w * val


E1RM_FORMULAS: dict[str, Callable[[float, int], float]] = {
    "epley": _epley,
    "brzycki": _brzycki,
    "lombardi": _lombardi,
    "mayhew": _mayhew,
    "wathan": _wathan,
    "oconnor": _oconnor,
    "lander": _lander,
    "klw": _klw,
}

DEFAULT_E1RM_FORMULA = "epley"


def normalize_rpe(value: object) -> Optional[float]:
    """Validate/normalize an RPE value to the 1-10 scale in 0.5 steps.

    Lenient by design (RPE is subjective and optional): returns None for
    None/non-numeric/non-positive input, otherwise clamps to [1, 10] and snaps
    to the nearest 0.5. Never raises.
    """
    if value is None:
        return None
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    if v < 1.0:
        v = 1.0
    elif v > 10.0:
        v = 10.0
    # Snap to the 0.5 grid.
    return round(v * 2) / 2.0


def rpe_to_rir(rpe: object) -> Optional[int]:
    """Convert RPE (1-10, 0.5 steps) to reps-in-reserve (RIR).

    RPE 10 = failure -> 0 RIR; RPE 9 -> 1; ... RPE 1 -> 9. Returns None
    for invalid input (lenient, like normalize_rpe)."""
    normalized = normalize_rpe(rpe)
    if normalized is None:
        return None
    return max(0, min(9, int(round(10.0 - normalized))))


def aggregate_e1rms(values: object, top_n: int = 3) -> Optional[float]:
    """Robust day-level e1RM: median of the top ``top_n`` estimates.

    A single outlier set (typo, unusual technique day) should not define
    a whole day. With fewer than top_n values, the median of all is used.
    Returns None for empty/invalid input.
    """
    try:
        vals = sorted(
            (float(v) for v in values  # type: ignore[arg-type]
             if isinstance(v, (int, float)) and math.isfinite(float(v)) and float(v) > 0),
            reverse=True,
        )
    except TypeError:
        return None
    if not vals:
        return None
    top = vals[: max(1, int(top_n))]
    n = len(top)
    mid = n // 2
    if n % 2 == 1:
        return round(top[mid], 2)
    return round((top[mid - 1] + top[mid]) / 2.0, 2)


def formula_spread(
    weight: Optional[float],
    reps: Optional[int],
    rpe: object = None,
) -> Optional[dict[str, float]]:
    """Spread between Epley and Brzycki estimates (RPE-corrected if given).

    Returns {"min": ..., "max": ..., "spread_pct": ...} or None when not
    estimable. Used as a cheap confidence signal: a small spread means the
    estimate is formula-robust; a large one (usually high reps) means it is not.
    """
    epley = estimate_1rm(weight, reps, formula="epley", rpe=rpe)
    brzycki = estimate_1rm(weight, reps, formula="brzycki", rpe=rpe)
    if epley is None or brzycki is None:
        return None
    lo, hi = min(epley, brzycki), max(epley, brzycki)
    return {
        "min": round(lo, 2),
        "max": round(hi, 2),
        "spread_pct": round((hi - lo) / lo * 100.0, 1) if lo > 0 else 0.0,
    }


# --------------------------------------------------------------------------- #
# Set-quality fields (H2, 22.12.2026)
# --------------------------------------------------------------------------- #

SET_TYPES: tuple[str, ...] = ("warmup", "working", "top", "drop", "failure")
DEFAULT_SET_TYPE = "working"


def normalize_rir(value: object) -> Optional[float]:
    """Validate/normalize RIR (reps in reserve) to the 0-6 scale in 0.5 steps.

    Lenient like normalize_rpe: None for None/non-numeric/non-positive input,
    otherwise clamped to [0, 6] and snapped to the nearest 0.5. Never raises.
    """
    if value is None:
        return None
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v < 0:
        return None
    if v > 6.0:
        v = 6.0
    return round(v * 2) / 2.0


def normalize_set_type(value: object) -> Optional[str]:
    """Normalize a set_type string (case-insensitive) to a canonical value.

    Returns one of SET_TYPES, or None for missing/unknown input. Callers
    default None to DEFAULT_SET_TYPE at write time.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    return cleaned if cleaned in SET_TYPES else None


def estimate_1rm(
    weight: Optional[float],
    reps: Optional[int],
    formula: str = DEFAULT_E1RM_FORMULA,
    rpe: object = None,
) -> Optional[float]:
    """Return the estimated 1RM for a set, or None if it cannot be estimated.

    Convention (locked with Lucas): ``reps <= 1`` means the set *is* the
    measured 1RM, so the weight is returned verbatim — no formula, no
    Epley overshoot. Returns None for non-positive weight, missing/zero reps,
    or unparseable input.

    H1 (22.12.): ``rpe`` (1-10) corrects for early termination: the formula
    is applied to ``reps + RIR`` where RIR = 10 - RPE. Missing or invalid
    RPE falls back to the plain reps-based estimate.
    """
    if weight is None or reps is None:
        return None
    try:
        w = float(weight)
        r = int(reps)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(w) or w <= 0 or r <= 0:
        return None
    if r <= 1:
        # Measured 1RM — a single-rep set defines the maximum.
        return w
    # H1: RPE correction — a set stopped early (RPE < 10) implicitly held
    # ``rir`` more reps in reserve; estimate the 1RM from the effective
    # rep count reps + RIR. RPE 10 / missing RPE = current behaviour.
    rir = rpe_to_rir(rpe)
    if rir:
        r = r + rir
    fn = E1RM_FORMULAS.get(formula, _epley)
    try:
        val = fn(w, r)
    except (OverflowError, ValueError, ZeroDivisionError):
        val = _epley(w, r)
    if val is None or not math.isfinite(val) or val <= 0:
        val = _epley(w, r)
    # An e1RM can never be below the weight lifted for at least one rep.
    return max(val, w)


# --------------------------------------------------------------------------- #
# Intensity zones (% of 1RM)
# --------------------------------------------------------------------------- #
# Practical rule-of-thumb (NSCA-style). Tuples are (lower_inclusive, upper,
# key, label). Boundaries use lo <= pct < hi so adjacent zones never overlap.
INTENSITY_ZONES: tuple[tuple[float, float, str, str], ...] = (
    (85.0, 100.0001, "maximal_strength", "Maximalkraft (1-5 Wdh)"),
    (75.0, 85.0, "strength", "Kraft (5-8 Wdh)"),
    (65.0, 75.0, "hypertrophy", "Hypertrophie (8-12 Wdh)"),
    (0.0, 65.0, "endurance", "Kraftausdauer (12+ Wdh)"),
)


def intensity_zone(pct_1rm: Optional[float]) -> tuple[Optional[str], Optional[str]]:
    """Return ``(zone_key, zone_label)`` for a percentage of 1RM.

    ``(None, None)`` when the percentage is missing or out of range.
    """
    if pct_1rm is None:
        return None, None
    try:
        pct = float(pct_1rm)
    except (TypeError, ValueError):
        return None, None
    if not math.isfinite(pct) or pct < 0:
        return None, None
    for lo, hi, key, label in INTENSITY_ZONES:
        if lo <= pct < hi:
            return key, label
    return None, None


# --------------------------------------------------------------------------- #
# Relative strength (Kraft-Achse, vs bodyweight) — Phase 2/3 groundwork
# --------------------------------------------------------------------------- #
# Male relative-strength tiers (1RM / bodyweight). Female thresholds run lower
# on upper-body lifts; kept out of Phase 1 scope. Transparent + tunable.
MALE_RELATIVE_STRENGTH_TIERS: tuple[tuple[float, str], ...] = (
    (2.0, "elite"),
    (1.75, "advanced"),
    (1.25, "intermediate"),
    (0.75, "novice"),
    (0.5, "beginner"),
)


def relative_strength_level(
    e1rm: Optional[float], bodyweight: Optional[float]
) -> Optional[str]:
    """Classify an e1RM against bodyweight into a strength tier name.

    Returns None when either input is missing/non-positive.
    """
    if e1rm is None or bodyweight is None:
        return None
    try:
        lift = float(e1rm)
        bw = float(bodyweight)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lift) or lift <= 0 or not math.isfinite(bw) or bw <= 0:
        return None
    ratio = lift / bw
    for threshold, name in MALE_RELATIVE_STRENGTH_TIERS:
        if ratio >= threshold:
            return name
    return "beginner"


# --------------------------------------------------------------------------- #
# Datenlage-Achse — coaching data-basis maturity (Lucas' Level 1/2/3)
# --------------------------------------------------------------------------- #
# Transparent, tunable thresholds. Level is a per-client (global) property.
#   Level 1 = keine/minimale Datenlage  -> blinde, generische Vorschläge
#   Level 2 = gute Datenlage über Zeit   -> datenbasierte Einzelvorschläge
#   Level 3 = lange Datenlage + Muster    -> Stärken/Schwächen erkennbar
DATA_QUALITY_L2 = {"weeks": 4, "days": 8, "sets": 30}
DATA_QUALITY_L3 = {"weeks": 12, "days": 24, "sets": 100}
# Level 3 (patterns) additionally requires consistent/regular training; an
# irregular client cannot show reliable strengths/weaknesses yet.
DATA_QUALITY_L3_MAX_REGULARITY_CV = 1.0


def data_quality_level(
    weeks_span: Optional[float],
    distinct_days: Optional[int],
    total_sets: Optional[int],
    regularity_cv: Optional[float] = None,
) -> int:
    """Classify the coaching data basis into level 1, 2 or 3.

    ``regularity_cv`` is the coefficient of variation of the gaps between
    training sessions (lower = more regular). When it is provided and above
    the level-3 threshold, the level is capped at 2 — an irregular client has
    too vague a data basis for reliable pattern detection.
    """
    def _num(v: Optional[float]) -> float:
        try:
            f = float(v) if v is not None else 0.0
        except (TypeError, ValueError):
            return 0.0
        return f if math.isfinite(f) and f > 0 else 0.0

    weeks = _num(weeks_span)
    days = float(distinct_days or 0)
    sets = float(total_sets or 0)

    level = 1
    if weeks >= DATA_QUALITY_L2["weeks"] and days >= DATA_QUALITY_L2["days"] and sets >= DATA_QUALITY_L2["sets"]:
        level = 2
    if (
        level == 2
        and weeks >= DATA_QUALITY_L3["weeks"]
        and days >= DATA_QUALITY_L3["days"]
        and sets >= DATA_QUALITY_L3["sets"]
    ):
        level = 3

    # Regularity cap: level 3 needs a consistent training rhythm.
    if level == 3 and regularity_cv is not None:
        cv = _num(regularity_cv)
        if cv > DATA_QUALITY_L3_MAX_REGULARITY_CV:
            level = 2
    return level