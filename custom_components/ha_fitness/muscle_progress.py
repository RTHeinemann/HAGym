"""Phase 3c: Muskelgruppen-Fortschritt — relative Stärke-Ratio + intra-indueller Trend.

Nur Pure Functions (keine Home-Assistant-Imports — gleiches Muster wie
coaching.py / projection.py / auto_goals.py / history_funfacts.py).

Lucas-Freigabe 21.12.2026 ("Perfekt mach A und B"):

A) Relative Staerke-Ratio: e1RM / Koerpergewicht pro Muskelgruppe.
   Ohne externe Normen ueber User hinweg vergleichbar; Headline =
   maximale Ratio ueber die PRIMARY-Mappings der Gruppe.

B) Intra-indueller Trend (H5, 22.12.2026): Theil-Sen-Robuststeigung
  ueber die Taeglichen Best-e1RM-Werte (Median aller Paar-Steilheiten,
  resistent gegen Ausreisser) statt Max-vs-Max. trend_pct = gefittete
  Aenderung ueber die beobachtete Spanne in %; trend_confidence aus
  Residual-Streuung und Anzahl der Trainingstage. Gating: mindestens
  6 Trainingstage und >= 28 Tage Spanne, sonst ehrlich None mit
  Grund (insufficient_days / insufficient_span).

Ehrlich-Regeln (gleiche Philosophie wie der Rest der Coaching-Schicht):
- Kein Koerpergewicht -> ratio None (Trend laeuft weiter, e1RM-basiert)
- Keine Baseline (gesamte Historie im aktuellen Fenster) -> trend None
- Weniger als 3 Trainingstage oder < 14 Tage Spanne -> trend None
  (mit trend_reason)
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
    "theil_sen_trend",
    "DEFAULT_WINDOW_DAYS",
    "DEFAULT_MIN_TREND_DAYS",
    "DEFAULT_MIN_TREND_SPAN_DAYS",
    "DEFAULT_MIN_RECENT_SETS",
]

DEFAULT_WINDOW_DAYS = 28
# H5: Theil-Sen-Gating (ersetzt das alte min_recent_sets-Gate).
# H6-Backtest (22.12., LIVE-Historie): 3 Tage / 14 d Spanne -> MAE 84 %
# (28 d) bzw. 191 % (56 d); 6 Tage / 28 d -> MAE 32 % bzw. 5 %.
DEFAULT_MIN_TREND_DAYS = 6
DEFAULT_MIN_TREND_SPAN_DAYS = 28
# Backwards-compat-Alias (frueheres min_recent_sets-Gate).
DEFAULT_MIN_RECENT_SETS = DEFAULT_MIN_TREND_DAYS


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


def _median(values: list[float]) -> float:
    """Median einer nicht-leeren Liste."""
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 == 1 else (ordered[mid - 1] + ordered[mid]) / 2.0


def theil_sen_trend(
    daily_best: dict[str, float],
    min_days: int = DEFAULT_MIN_TREND_DAYS,
    min_span_days: int = DEFAULT_MIN_TREND_SPAN_DAYS,
) -> dict[str, Any]:
    """Theil-Sen-Trend über tägliche Best-e1RM-Werte (H5).

    ``daily_best``: {ISO-Datum: bestes e1RM an diesem Tag}. Steigung =
    Median aller paarweisen Steigungen (robust gegen Ausreißer);
    Achsenabschnitt = Median(y - slope*x). trend_pct = gefittete
    Änderung über die beobachtete Spanne relativ zum Fit am
    ersten Tag, in Prozent.

    Gating: < ``min_days`` Trainingstage -> ``insufficient_days``;
    Spanne < ``min_span_days`` -> ``insufficient_span``; sonst
    trend_pct + trend_confidence (0-1, aus Residual-MAD relativ zum
    Niveau und Tageszahl).
    """
    if not daily_best:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "no_data",
                "trend_days": 0, "trend_span_days": 0}
    points = sorted((key, float(value)) for key, value in daily_best.items())
    n = len(points)
    if n < 2:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "insufficient_days",
                "trend_days": n, "trend_span_days": 0}
    try:
        first_day = datetime.fromisoformat(points[0][0]).date()
        last_day = datetime.fromisoformat(points[-1][0]).date()
    except ValueError:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "no_data",
                "trend_days": n, "trend_span_days": 0}
    span_days = (last_day - first_day).days
    if n < min_days:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "insufficient_days",
                "trend_days": n, "trend_span_days": span_days}
    if span_days < min_span_days:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "insufficient_span",
                "trend_days": n, "trend_span_days": span_days}

    # Bei sehr vielen Tagen ausduennen, damit die O(n^2)-Paare handlich bleiben.
    if n > 200:
        step = (n + 199) // 200
        points = points[::step]
        n = len(points)
    xs = [(datetime.fromisoformat(key).date() - first_day).days for key, _ in points]
    ys = [value for _, value in points]

    slopes: list[float] = []
    for i in range(n):
        for j in range(i + 1, n):
            dx = xs[j] - xs[i]
            if dx > 0:
                slopes.append((ys[j] - ys[i]) / dx)
    if not slopes:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "insufficient_days",
                "trend_days": len(xs), "trend_span_days": span_days}
    slope = _median(slopes)
    intercept = _median([y - slope * x for x, y in zip(xs, ys)])
    fitted_first = intercept
    if fitted_first is None or fitted_first <= 0:
        return {"trend_pct": None, "trend_confidence": None, "trend_reason": "no_data",
                "trend_days": len(xs), "trend_span_days": span_days}
    trend_pct = round(slope * span_days / fitted_first * 100.0, 1)

    # Confidence: Residual-MAD relativ zum Niveau + Tageszahl.
    residuals = [y - (intercept + slope * x) for x, y in zip(xs, ys)]
    mad = _median([abs(r - _median(residuals)) for r in residuals])
    level = max(_median(ys), 1e-9)
    spread = mad / level
    confidence = max(0.0, min(1.0, 1.0 - spread / 0.05)) * min(1.0, len(xs) / 7.0)
    return {
        "trend_pct": trend_pct,
        "trend_confidence": round(confidence, 2),
        "trend_reason": None,
        "trend_days": len(xs),
        "trend_span_days": span_days,
        # Fit-Parameter fuer Vorhersagen (Backtest H6): fitted(day) =
        # intercept + slope_per_day * (day - first_day).days
        "slope_per_day": round(slope, 4),
        "intercept": round(intercept, 2),
        "first_day": points[0][0],
    }


def build_user_muscle_progress(
    user_sets: list[dict[str, Any]],
    muscle_map: dict[str, list[dict[str, Any]]],
    bodyweight: Optional[float] = None,
    exercise_names: Optional[dict[str, str]] = None,
    group_names: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
    window_days: int = DEFAULT_WINDOW_DAYS,
    min_trend_days: int = DEFAULT_MIN_TREND_DAYS,
    min_trend_span_days: int = DEFAULT_MIN_TREND_SPAN_DAYS,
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
                "daily_best": {},
            },
        )
        agg["total_count"] += 1
        if e1rm is not None:
            if dt is not None:
                day_key = dt.date().isoformat()
                prev_best = agg["daily_best"].get(day_key)
                if prev_best is None or e1rm > prev_best:
                    agg["daily_best"][day_key] = e1rm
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
        # H5: Theil-Sen ueber die taeglichen Best-e1RM-Werte (ganze
        # Historie, robust gegen Ausreisser) statt Max-vs-Max.
        trend_result = theil_sen_trend(
            agg["daily_best"],
            min_days=min_trend_days,
            min_span_days=min_trend_span_days,
        )
        trend_pct: Optional[float] = trend_result["trend_pct"]
        trend_confidence = trend_result["trend_confidence"]
        trend_reason = trend_result["trend_reason"]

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
                    "trend_confidence": None,
                    "trend_reason": None,
                    "trend_exercises": 0,
                    "recent_sets": 0,
                    "training_days": 0,
                    "_trend_entries": [],
                    "_trend_conf_entries": [],
                    "_trend_reasons": [],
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
            if trend_confidence is not None:
                bundle["_trend_conf_entries"].append((trend_confidence, weight_factor))
            if trend_reason is not None:
                bundle["_trend_reasons"].append(trend_reason)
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
                    "trend_confidence": trend_confidence,
                    "trend_reason": trend_reason,
                    "trend_days": trend_result["trend_days"],
                    "trend_span_days": trend_result["trend_span_days"],
                    "recent_sets": recent_count,
                    "total_sets": agg["total_count"],
                }
            )

    # --- finalize ----------------------------------------------------------
    result: dict[str, dict[str, Any]] = {}
    for mg_id, bundle in groups.items():
        trend_pct, trend_count = _weighted_mean_trend(bundle.pop("_trend_entries"))
        _conf_entries = bundle.pop("_trend_conf_entries")
        _reasons = bundle.pop("_trend_reasons")
        if _conf_entries:
            bundle["trend_confidence"], _ = _weighted_mean_trend(_conf_entries)
            bundle["trend_confidence"] = round(float(bundle["trend_confidence"]), 2)
        else:
            bundle["trend_confidence"] = None
        if trend_pct is not None:
            bundle["trend_reason"] = None
        elif _reasons:
            # Haeufigster Grund unter den Uebungen mit Daten.
            bundle["trend_reason"] = max(set(_reasons), key=_reasons.count)
        else:
            bundle["trend_reason"] = "no_data"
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
