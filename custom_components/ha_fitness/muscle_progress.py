"""Phase 3c: Muskelgruppen-Fortschritt — relative Stärke-Ratio + intra-indueller Trend.

Nur Pure Functions (keine Home-Assistant-Imports — gleiches Muster wie
coaching.py / projection.py / auto_goals.py / history_funfacts.py).

Lucas-Freigabe 21.12.2026 ("Perfekt mach A und B"):

A) Relative Staerke-Ratio: e1RM / Koerpergewicht pro Muskelgruppe.
   Ohne externe Normen ueber User hinweg vergleichbar; Headline =
   maximale Ratio ueber die PRIMARY-Mappings der Gruppe.

B) Intra-indueller Trend: e1RM-Aenderung pro Uebung gegen ein
  _frueheres Fenster (recent max vs. Vor-Fenster-Max), gewichtet
   mit dem Mapping-weight_factor auf Muskelgruppe aggregiert.
   Das ist das staerkste "Kommt der Client voran"-Signal —
   funktioniert fuer jede Uebung, ohne Norm-Problem.

Ehrlich-Regeln (gleiche Philosophie wie der Rest der Coaching-Schicht):
- Kein Koerpergewicht -> ratio None (Trend laeuft weiter, e1RM-basiert)
- Keine Baseline (gesamte Historie im aktuellen Fenster) -> trend None
- Zu wenige Sätze im aktuellen Fenster (< min_recent_sets) -> trend None
- Gruppen ohne Daten fehlen im Bundle (kein Raten, keine Platzhalter)
- Cardio-Sätze mit weight=None/0 liefern estimate_1rm=None und
  fallen dadurch automatisch raus — das M:N-Mapping ist der Filter.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .strength import estimate_1rm

__all__ = [
    "build_user_muscle_progress",
    "DEFAULT_WINDOW_DAYS",
    "DEFAULT_MIN_RECENT_SETS",
]

DEFAULT_WINDOW_DAYS = 28
DEFAULT_MIN_RECENT_SETS = 3


def _parse_dt(value: object) -> Optional[datetime]:
    """Parse a created_at value into an aware UTC datetime; None if unparseable."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip()
        if not s:
            return None
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _weighted_mean_trend(entries: list[tuple[Optional[float], float]]) -> tuple[Optional[float], int]:
    """Weighted mean of per-exercise trends. Returns (trend_pct, contributing_count).

    Weight = mapping weight_factor. If all weights are 0, fall back to a
    plain mean (honest instead of dividing by zero). Trends of None are
    skipped entirely.
    """
    pairs = [(trend, weight) for trend, weight in entries if trend is not None]
    if not pairs:
        return None, 0
    weight_total = sum(max(float(weight or 0.0), 0.0) for _, weight in pairs)
    if weight_total <= 0.0:
        mean = sum(float(trend) for trend, _ in pairs) / len(pairs)
    else:
        mean = (
            sum(float(trend) * max(float(weight or 0.0), 0.0) for trend, weight in pairs)
            / weight_total
        )
    return round(mean, 1), len(pairs)


def build_user_muscle_progress(
    user_sets: list[dict[str, Any]],
    muscle_map: dict[str, list[dict[str, Any]]],
    bodyweight: Optional[float] = None,
    exercise_names: Optional[dict[str, str]] = None,
    group_names: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
    window_days: int = DEFAULT_WINDOW_DAYS,
    min_recent_sets: int = DEFAULT_MIN_RECENT_SETS,
) -> dict[str, dict[str, Any]]:
    """Build the per-muscle-group progress bundle for one user lane.

    ``user_sets``: rows like {exercise_id, weight, reps, rpe, metric_type,
    created_at} — the stored weight is already the EFFECTIVE load (Phase
    3a.2 convention), so no re-scaling happens here.

    ``muscle_map``: exercise_id -> [{muscle_group_id, role, weight_factor}].
    The coordinator filters this map to enabled muscle groups before calling.

    Returns {muscle_group_id: bundle}; groups without any set are absent.
    """
    if not user_sets or not muscle_map:
        return {}
    exercise_names = exercise_names or {}
    group_names = group_names or {}
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)

    bw: Optional[float] = None
    if bodyweight is not None:
        try:
            bw_value = float(bodyweight)
        except (TypeError, ValueError):
            bw_value = 0.0
        if bw_value > 0:
            bw = bw_value

    # --- per-exercise aggregation over the full user history ----------------
    per_exercise: dict[str, dict[str, Any]] = {}
    for row in user_sets:
        ex_id = str(row.get("exercise_id") or "").strip()
        if not ex_id or ex_id not in muscle_map:
            continue
        dt = _parse_dt(row.get("created_at"))
        e1rm = estimate_1rm(row.get("weight"), row.get("reps"), rpe=row.get("rpe"))
        agg = per_exercise.setdefault(
            ex_id,
            {
                "e1rm_current": None,
                "e1rm_baseline": None,
                "e1rm_recent_max": None,
                "recent_count": 0,
                "total_count": 0,
                "days": set(),
            },
        )
        agg["total_count"] += 1
        if e1rm is not None:
            current = agg["e1rm_current"]
            if current is None or e1rm > current:
                agg["e1rm_current"] = e1rm
            if dt is not None and dt < cutoff:
                baseline = agg["e1rm_baseline"]
                if baseline is None or e1rm > baseline:
                    agg["e1rm_baseline"] = e1rm
            if dt is not None and dt >= cutoff:
                recent_max = agg["e1rm_recent_max"]
                if recent_max is None or e1rm > recent_max:
                    agg["e1rm_recent_max"] = e1rm
        if dt is not None and dt >= cutoff:
            agg["recent_count"] += 1
            day = dt.date().isoformat()
            agg["days"].add(day)

    # --- group bundles ---------------------------------------------------
    groups: dict[str, dict[str, Any]] = {}
    for ex_id, mappings in muscle_map.items():
        agg = per_exercise.get(ex_id)
        if agg is None:
            continue
        current_e1rm = agg["e1rm_current"]
        baseline_e1rm = agg["e1rm_baseline"]
        recent_max = agg["e1rm_recent_max"]
        recent_count = agg["recent_count"]
        trend_gated = (
            baseline_e1rm is not None
            and baseline_e1rm > 0
            and recent_max is not None
            and recent_count >= min_recent_sets
        )
        trend_pct: Optional[float] = None
        if trend_gated:
            trend_pct = round((recent_max - baseline_e1rm) / baseline_e1rm * 100.0, 1)

        for mapping in mappings:
            mg_id = str(mapping.get("muscle_group_id") or "").strip()
            if not mg_id:
                continue
            role = str(mapping.get("role") or "").strip() or "secondary"
            try:
                weight_factor = float(mapping.get("weight_factor") or 0.0)
            except (TypeError, ValueError):
                weight_factor = 0.0
            weight_factor = max(0.0, min(1.0, weight_factor))

            bundle = groups.setdefault(
                mg_id,
                {
                    "muscle_group_id": mg_id,
                    "name": group_names.get(mg_id) or mg_id,
                    "ratio": None,
                    "ratio_basis": None,
                    "e1rm_current": None,
                    "trend_pct": None,
                    "trend_exercises": 0,
                    "recent_sets": 0,
                    "training_days": 0,
                    "_trend_entries": [],
                    "_primary_ratios": [],
                    "_all_ratios": [],
                    "_e1rm_primary": None,
                    "_e1rm_all": None,
                    "_exercises": [],
                    "_days": set(),
                },
            )
            bundle["recent_sets"] += recent_count
            bundle["_days"] |= agg["days"]
            bundle["_trend_entries"].append((trend_pct, weight_factor))
            if current_e1rm is not None:
                # e1rm_current folgt der Ratio-Basis (primary wenn vorhanden,
                # sonst secondary-Fallback) — damit ratio == e1rm/KG exakt gilt.
                if role == "primary":
                    prim = bundle["_e1rm_primary"]
                    if prim is None or current_e1rm > prim:
                        bundle["_e1rm_primary"] = current_e1rm
                all_e1rm = bundle["_e1rm_all"]
                if all_e1rm is None or current_e1rm > all_e1rm:
                    bundle["_e1rm_all"] = current_e1rm
            if current_e1rm is not None and bw is not None:
                ratio = current_e1rm / bw
                bundle["_all_ratios"].append(ratio)
                if role == "primary":
                    bundle["_primary_ratios"].append(ratio)
            bundle["_exercises"].append(
                {
                    "exercise_id": ex_id,
                    "name": exercise_names.get(ex_id) or ex_id,
                    "role": role,
                    "weight_factor": weight_factor,
                    "e1rm_current": (
                        round(current_e1rm, 1) if current_e1rm is not None else None
                    ),
                    "e1rm_baseline": (
                        round(baseline_e1rm, 1) if baseline_e1rm is not None else None
                    ),
                    "trend_pct": trend_pct,
                    "recent_sets": recent_count,
                    "total_sets": agg["total_count"],
                }
            )

    # --- finalize ----------------------------------------------------------
    result: dict[str, dict[str, Any]] = {}
    for mg_id, bundle in groups.items():
        trend_pct, trend_count = _weighted_mean_trend(bundle.pop("_trend_entries"))
        primary_ratios = bundle.pop("_primary_ratios")
        all_ratios = bundle.pop("_all_ratios")
        exercises = bundle.pop("_exercises")
        bundle["training_days"] = len(bundle.pop("_days"))
        primary_e1rm = bundle.pop("_e1rm_primary")
        all_e1rm = bundle.pop("_e1rm_all")
        exercises.sort(
            key=lambda entry: (-float(entry.get("weight_factor") or 0.0), str(entry.get("name") or ""))
        )
        bundle["trend_pct"] = trend_pct
        bundle["trend_exercises"] = trend_count
        if primary_e1rm is not None:
            bundle["e1rm_current"] = round(primary_e1rm, 1)
        elif all_e1rm is not None:
            bundle["e1rm_current"] = round(all_e1rm, 1)
        else:
            bundle["e1rm_current"] = None
        if primary_ratios:
            bundle["ratio"] = round(max(primary_ratios), 3)
            bundle["ratio_basis"] = "primary"
        elif all_ratios:
            bundle["ratio"] = round(max(all_ratios), 3)
            bundle["ratio_basis"] = "secondary_fallback"
        else:
            bundle["ratio"] = None
            bundle["ratio_basis"] = None
        bundle["exercises"] = exercises
        result[mg_id] = bundle

    ordered = {mg_id: result[mg_id] for mg_id in sorted(result)}
    return ordered
