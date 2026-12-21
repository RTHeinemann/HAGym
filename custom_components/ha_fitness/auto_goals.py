"""Phase 3a: Conservative auto-goals + milestones (pure functions).

NO Home Assistant imports here — pure stdlib only (same pattern as
coaching.py / projection.py). This is the coaching layer on top of
standards.py: it turns (profile, e1RM per pattern, bodyweight) into the
per-user strength-level bundle that the coordinator caches and the
sensors/card read.

Design (Lucas, 21.12.2026):
- Lucas does NOT set strength goals manually for the big three — the system
  derives them from scientific norms (sex + age band) as conservative
  auto-goals: the lower edge of the next level's percentile band.
- Milestones = the published decile cut-points ABOVE the current ratio,
  expressed as kg targets for the user's bodyweight, with level boundaries
  (P20/P40/P70/P90) flagged so the UI can highlight level-ups.
- Everything stays honest: no profile / no e1RM / no bodyweight / age < 12
  => no bundle for that pattern (never guess).
"""

from __future__ import annotations

from typing import Any

from .standards import (
    CAVEAT_REFERENCE_POPULATION,
    CLASSIFIABLE_PATTERNS,
    LEVEL_BAND_EDGES,
    classify_strength,
)

# Percentile edges that separate the 5 levels (inclusive lower edges of
# levels 2..5). Used to flag milestone level boundaries.
_LEVEL_BOUNDARY_PCTS: frozenset[int] = frozenset(LEVEL_BAND_EDGES[1:])


def build_milestones(
    level: int,
    deciles: tuple[float, ...],
    bodyweight: float,
) -> list[dict[str, Any]]:
    """Decile cut-points above the user's current level, as kg targets.

    The current level's upper edge is where the user sits; every published
    decile cut-point above it becomes a milestone. Level-boundary cut-points
    (P20/P40/P70/P90) are flagged ``is_level_boundary`` so the UI can
    celebrate level-ups. Empty list when already Elite (nothing published
    above P90 — honest: no headroom claim).
    """
    if level >= 5:
        return []
    # Cut-points at/above the next level's lower edge.
    edge_pct = LEVEL_BAND_EDGES[level]  # level 1..4 -> edges 20/40/70/90
    milestones: list[dict[str, Any]] = []
    for idx, pct in enumerate((10, 20, 30, 40, 50, 60, 70, 80, 90)):
        if pct < edge_pct:
            continue
        ratio = deciles[idx]
        milestones.append(
            {
                "percentile": pct,
                "ratio": ratio,
                "weight_kg": round(ratio * bodyweight, 1),
                "is_level_boundary": pct in _LEVEL_BOUNDARY_PCTS,
            }
        )
    return milestones


def build_pattern_bundle(
    pattern: str,
    profile: dict[str, Any] | None,
    e1rm: float | None,
    bodyweight: float | None,
    ref_year: int | None = None,
) -> dict[str, Any] | None:
    """Build the strength-level bundle for one user+pattern; None if not classifiable.

    ``profile`` carries the user's sex + birth_year (user_profiles table).
    Returns None (honest) when the classification is impossible — see
    standards.classify_strength for the gating rules.
    """
    if profile is None:
        return None
    result = classify_strength(
        pattern=pattern,
        sex=profile.get("sex"),
        birth_year=profile.get("birth_year"),
        e1rm=e1rm,
        bodyweight=bodyweight,
        ref_year=ref_year,
    )
    if result is None:
        return None
    return {
        "pattern": result.pattern,
        "level": result.level,
        "level_label": result.level_label,
        "percentile": round(result.percentile, 1),
        "ratio": round(result.ratio, 3),
        "e1rm_kg": result.e1rm,
        "bodyweight_kg": result.bodyweight,
        "age_band": result.age_band,
        "interpolated": result.interpolated,
        "next_level": result.next_level,
        "next_level_ratio": result.next_level_ratio,
        # Conservative auto-goal (Lucas): lower edge of the next level band.
        "next_goal_weight_kg": (
            round(result.next_level_weight, 1)
            if result.next_level_weight is not None
            else None
        ),
        "milestones": build_milestones(result.level, result.deciles, result.bodyweight),
        "caveat": CAVEAT_REFERENCE_POPULATION,
    }


def build_user_strength_levels(
    profile: dict[str, Any] | None,
    e1rm_by_pattern: dict[str, float | None],
    bodyweight: float | None,
    ref_year: int | None = None,
) -> dict[str, dict[str, Any]]:
    """Build the per-user strength-level bundle for all classifiable patterns.

    Returns {} when no profile exists (the common pre-Phase-3a state) — the
    sensors then show ``unknown`` honestly. Only the three big lifts with
    published norms are included; every other exercise stays unclassified.
    """
    if profile is None:
        return {}
    bundle: dict[str, dict[str, Any]] = {}
    for pattern in sorted(CLASSIFIABLE_PATTERNS):
        built = build_pattern_bundle(
            pattern=pattern,
            profile=profile,
            e1rm=e1rm_by_pattern.get(pattern),
            bodyweight=bodyweight,
            ref_year=ref_year,
        )
        if built is not None:
            bundle[pattern] = built
    return bundle
