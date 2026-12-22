"""Muscle Body Map — periodische Muskelgruppen-Aktivität (pure functions).

Aggregiert pro User-Lane und Muskelgruppe über vier Zeiträume:
Trainingstage, Roh-Satzanzahl, gewichtetes Trainingsvolumen und Top-Übungen.

Vertrag (Lucas-Entscheidungen 22.12.2026, siehe docs/MUSCLE_BODY_MAP.md):
- Trainingstage und Satzanzahl zählen nur Rollen ``primary`` + ``secondary``
  (Stabilisatoren verzerren die Häufigkeitskarte nicht).
- Gewichtetes Volumen über ALLE Rollen, bestehende Formel:
  ``weight * reps * (2 wenn double_count) * weight_factor``,
  Warmup-Sätze mit Volumen 0 (persistierte Konvention, H2).
  Das ist bewusst NICHT die in set_logs gespeicherte ``volume`` — die
  ``_get_user_sets``-Abfrage liefert kein volume-Feld; die Formel hier ist
  mit ``_persist_set`` identisch (effektive Last, Phase 3a.2).
- Zeitraumgrenze: ``created_at >= now - timedelta(days=N)`` (UTC).
- ``metric_type != "strength"`` wird übersprungen (Cardio ohne belastbare
  Muskelgruppenzuordnung).
- Gruppen ohne Daten erscheinen bei übergebenem ``all_group_ids`` mit
  Null-Werten — „keine Daten" bleibt unterscheidbar von „nicht trainiert".
- Legacy: fehlende Rolle -> ``"secondary"``; fehlendes/ungültiges
  ``weight_factor`` -> 0.0. Legacy-Gewichte werden NICHT geclampd.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

__all__ = [
    "PERIOD_DAYS",
    "DEFAULT_PERIOD",
    "COUNTING_ROLES",
    "build_user_muscle_activity",
]

PERIOD_DAYS: dict[str, int] = {
    "last_7_days": 7,
    "last_14_days": 14,
    "last_28_days": 28,
    "last_12_weeks": 84,
}

DEFAULT_PERIOD = "last_28_days"
COUNTING_ROLES = ("primary", "secondary")
TOP_EXERCISES_LIMIT = 3


def _parse_dt(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _as_float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _empty_period() -> dict[str, Any]:
    return {
        "training_days": 0,
        "sets": 0,
        "weighted_volume": 0.0,
        "top_exercises": [],
    }


def build_user_muscle_activity(
    user_sets: list[dict[str, Any]],
    muscle_map: dict[str, list[dict[str, Any]]],
    *,
    exercise_names: Optional[dict[str, str]] = None,
    group_names: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
    double_count_by_exercise: Optional[dict[str, bool]] = None,
    all_group_ids: Optional[list[str]] = None,
) -> dict[str, dict[str, Any]]:
    """Build the per-muscle-group activity bundle for one user lane.

    ``user_sets``: rows like {exercise_id, weight, reps, set_type,
    metric_type, created_at} (``_get_user_sets`` shape).
    ``muscle_map``: exercise_id -> [{muscle_group_id, role, weight_factor}];
    caller filters to enabled groups.

    Returns {muscle_group_id: bundle}; with ``all_group_ids`` every listed
    group is present (zeroed when dataless), otherwise only groups with at
    least one mapped set appear.
    """
    exercise_names = exercise_names or {}
    group_names = group_names or {}
    double_count_by_exercise = double_count_by_exercise or {}
    if now is None:
        now = datetime.now(timezone.utc)

    cutoffs = {key: now - timedelta(days=days) for key, days in PERIOD_DAYS.items()}

    groups: dict[str, dict[str, Any]] = {}

    def _group(mg_id: str) -> dict[str, Any]:
        bundle = groups.get(mg_id)
        if bundle is None:
            bundle = {
                "muscle_group_id": mg_id,
                "name": group_names.get(mg_id) or mg_id,
                "last_trained": None,
                "days_since_last": None,
                "roles": [],
                "periods": {key: _empty_period() for key in PERIOD_DAYS},
                "_last_dt": None,
                "_days": {key: set() for key in PERIOD_DAYS},
                "_top": {key: {} for key in PERIOD_DAYS},  # ex_id -> {weighted_volume, sets}
            }
            groups[mg_id] = bundle
        return bundle

    if all_group_ids:
        for mg_id in all_group_ids:
            _group(str(mg_id))

    for row in user_sets or []:
        ex_id = str(row.get("exercise_id") or "").strip()
        if not ex_id or ex_id not in muscle_map:
            continue
        metric_type = row.get("metric_type")
        if metric_type is not None and metric_type != "strength":
            continue
        dt = _parse_dt(row.get("created_at"))
        if dt is None:
            continue
        weight = _as_float(row.get("weight"))
        reps = int(_as_float(row.get("reps")))
        multiplier = 2 if double_count_by_exercise.get(ex_id) else 1
        set_volume = (
            0.0
            if str(row.get("set_type") or "working") == "warmup"
            else weight * reps * multiplier
        )
        day_key = dt.date().isoformat()
        active_periods = [key for key, cutoff in cutoffs.items() if dt >= cutoff]

        for mapping in muscle_map[ex_id]:
            mg_id = str(mapping.get("muscle_group_id") or "").strip()
            if not mg_id:
                continue
            role = str(mapping.get("role") or "").strip() or "secondary"
            weight_factor = _as_float(mapping.get("weight_factor"))
            bundle = _group(mg_id)
            if role not in bundle["roles"]:
                bundle["roles"].append(role)
            if bundle["_last_dt"] is None or dt > bundle["_last_dt"]:
                bundle["_last_dt"] = dt
            if not active_periods:
                continue
            weighted = set_volume * weight_factor
            for key in active_periods:
                period = bundle["periods"][key]
                period["weighted_volume"] += weighted
                if weighted:
                    top = bundle["_top"][key].setdefault(
                        ex_id, {"weighted_volume": 0.0, "sets": 0}
                    )
                    top["weighted_volume"] += weighted
                if role in COUNTING_ROLES:
                    period["sets"] += 1
                    bundle["_days"][key].add(day_key)
                    if weighted:
                        top = bundle["_top"][key].setdefault(
                            ex_id, {"weighted_volume": 0.0, "sets": 0}
                        )
                        top["sets"] += 1

    out: dict[str, dict[str, Any]] = {}
    for mg_id, bundle in groups.items():
        bundle["roles"] = sorted(bundle["roles"])
        last_dt = bundle.pop("_last_dt")
        days_by_period = bundle.pop("_days")
        top_by_period = bundle.pop("_top")
        if last_dt is not None:
            bundle["last_trained"] = last_dt.date().isoformat()
            bundle["days_since_last"] = (now.date() - last_dt.date()).days
        for key in PERIOD_DAYS:
            period = bundle["periods"][key]
            period["training_days"] = len(days_by_period[key])
            period["weighted_volume"] = round(period["weighted_volume"], 2)
            ranked = sorted(
                top_by_period[key].items(),
                key=lambda item: (-item[1]["weighted_volume"], item[0]),
            )
            period["top_exercises"] = [
                {
                    "name": exercise_names.get(ex_id) or ex_id,
                    "weighted_volume": round(entry["weighted_volume"], 2),
                    "sets": entry["sets"],
                }
                for ex_id, entry in ranked[:TOP_EXERCISES_LIMIT]
                if entry["weighted_volume"] > 0
            ]
            # Attribut-Groesse begrenzen (Recorder-Limit 16 KB): leere
            # Perioden weglassen; Cards behandeln fehlende Perioden als 0.
            if (
                period["training_days"] == 0
                and period["sets"] == 0
                and period["weighted_volume"] == 0.0
            ):
                del bundle["periods"][key]
        out[mg_id] = bundle
    return out
