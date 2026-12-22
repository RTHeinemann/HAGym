"""Phase 2c — Projektions-Engine (Pure Functions, keine HA-Imports).

Beantwortet Lucas' Frage (20.12.): "noch X Trainings bis zum Ziel".
Zwei unabhängige Projektions-Achsen:

1. **Stärke-Ziel pro Übung** (``project_strength_goal``):
   e1RM-Lücke zwischen aktueller bester Schätzung und Ziel
   (target_weight × target_reps -> erforderlicher e1RM). Prognose der
   benötigten Trainingseinheiten aus der **eigenen e1RM-Historie** der
   Übung: Least-Squares-Trend über die Tages-Bestwerte (kg/Woche).
   Gating: erst ab ``min_exercise_days`` Trainingstagen mit dieser Übung
   und ``min_span_days`` Tagen Spanne — sonst keine Zahl statt Raten.

2. **Datenlage-Level pro User** (``project_data_basis``):
   noch wie viele Trainingseinheiten bis Datenlage Level 2 bzw. 3
   (Lucas' Drei-Achsen-Modell). Bottleneck aus den drei L2/L3-Schwellen
   (Wochen-Spanne, Trainingstage, Kraft-Sätze), umgerechnet mit der
   echten Trainings-Frequenz des letzten Fensters.

Design-Regeln (wie in coaching.py):
- **Pure functions**: flache Daten rein, Dicts raus. Kein HA-Import.
- **Kein Raten**: ohne ausreichende Historie gibt es Status
  ``data_thin``/``inactive``/``blocked`` statt einer erfundenen Zahl.
- **Stabile Keys/IDs**: Status-Strings und Dict-Keys sind Vertrag für
  Sensoren, Cards und Automationen.
- Projektionen sind **grobe Schätzungen** bei konstanter
  Fortschritts-Rate — lineare Extrapolation gilt für Einsteiger, nicht
  für fortgeschrittene Periodisierung. Messages sagen das ehrlich.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from .strength import (
    DATA_QUALITY_L2,
    DATA_QUALITY_L3,
    DATA_QUALITY_L3_MAX_REGULARITY_CV,
    aggregate_e1rms,
    estimate_1rm,
)

# --------------------------------------------------------------------------- #
# Status-Konstanten (stabil für Automationen/UI)
# --------------------------------------------------------------------------- #
STATUS_PROJECTED = "projected"
STATUS_ACHIEVED = "achieved"
STATUS_NO_PROGRESS = "no_progress"
STATUS_DATA_THIN = "data_thin"
STATUS_NO_GOAL = "no_goal"
STATUS_MAX_LEVEL = "max_level"
STATUS_INACTIVE = "inactive"
STATUS_BLOCKED = "blocked"


@dataclass(frozen=True)
class ProjectionConfig:
    """Tunable thresholds for both projection axes."""

    # --- Stärke-Ziel-Achse -------------------------------------------------
    # Mindestanzahl distintos Übungstage im Fenster, damit ein Trend
    # überhaupt berechnet wird (weniger = zu verrauscht).
    # H6-Backtest (22.12., LIVE): lockeres Gate (4/21) -> MAE 84-191 %;
    # 6 Tage / 28 d Spanne -> MAE 32 % (28 d) / 5 % (56 d).
    min_exercise_days: int = 6
    # Mindest-Spanne (Tagerster->Tagletzter Mitwirkung der Übung) für
    # den Trend. Darunter: data_thin.
    min_span_days: float = 28.0
    # Ab dieser projection-Dauer (Wochen) wird long_horizon=True
    # gesetzt (Hint, keine Sperre — Ehrlichkeit vor Schönrechnen).
    long_horizon_weeks: float = 52.0
    # --- Datenlage-Achse ----------------------------------------------------
    # Fenster für die echte Trainings-Frequenz/Sätze-pro-Woche.
    recent_window_days: int = 28


def _to_float(value: Any) -> Optional[float]:
    try:
        f = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    if f is None or f != f or f in (float("inf"), float("-inf")):
        return None
    return f


def _parse_created_at(value: Any) -> Optional[datetime]:
    """Parse a set_logs.created_at value (UTC ISO-8601 string or datetime)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _day_key(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).date().isoformat()


def _best_e1rm(rows: list[dict[str, Any]]) -> Optional[float]:
    """Best estimated 1RM over rows (Epley; reps<=1 = gemessener 1RM)."""
    best: Optional[float] = None
    for row in rows:
        est = estimate_1rm(row.get("weight"), row.get("reps"), rpe=row.get("rpe"))
        if est is not None and (best is None or est > best):
            best = est
    return best


def _least_squares_slope(points: list[tuple[float, float]]) -> Optional[float]:
    """Slope (dy/dx) via ordinary least squares; None if undefined.

    ``points`` are (x, y) pairs. Returns None for <2 points or a
    constant x (denominator 0) — callers then treat the trend as
    unknown rather than zero.
    """
    n = len(points)
    if n < 2:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom <= 0:
        return None
    num = sum((x - mean_x) * (y - mean_y) for x, y in points)
    return num / denom


def _is_strength_row(row: dict[str, Any]) -> bool:
    return str(row.get("metric_type") or "strength") == "strength"


# --------------------------------------------------------------------------- #
# Achse 1: Stärke-Ziel pro Übung
# --------------------------------------------------------------------------- #

def project_strength_goal(
    *,
    exercise_id: str,
    exercise_name: str,
    target_weight: Any = None,
    target_reps: Any = None,
    goal_source: str = "user",
    rows: list[dict[str, Any]],
    now: Optional[datetime] = None,
    config: Optional[ProjectionConfig] = None,
) -> dict[str, Any]:
    """Project how many training sessions remain until a strength goal.

    Args:
        exercise_id/exercise_name: Identität der Übung (für Messages).
        target_weight/target_reps: Stärke-Ziel (Gewicht × Wdh).
        rows: Satzeilen dieser Übung (Bereitstellung: strength-Metric-Type
            wird herausgefiltert; Weight/Reps/Created_at erwartet).
        now: Referenzzeit (UTC); Default = jetzt.
        config: Schwellen-Overrides.

    Returns (stabile Keys):
        {
          "status": "projected"|"achieved"|"no_progress"|"data_thin"|"no_goal",
          "exercise_id", "exercise_name",
          "target_weight", "target_reps",
          "required_e1rm", "current_e1rm", "gap_kg",
          "weekly_gain_kg", "sessions_per_week",
          "weeks_until_goal", "sessions_until_goal",
          "long_horizon": bool,
          "message_de": str,
        }
        Zahlen-Felder sind None, wenn der Status keine Zahl erlaubt.
    """
    cfg = config or ProjectionConfig()
    name = exercise_name or exercise_id
    base: dict[str, Any] = {
        "status": STATUS_DATA_THIN,
        "exercise_id": exercise_id,
        "exercise_name": name,
        "goal_source": goal_source,
        "target_weight": _to_float(target_weight),
        "target_reps": target_reps,
        "required_e1rm": None,
        "current_e1rm": None,
        "gap_kg": None,
        "weekly_gain_kg": None,
        "sessions_per_week": None,
        "weeks_until_goal": None,
        "sessions_until_goal": None,
        "long_horizon": False,
        "message_de": "",
    }

    # --- Ziel validieren ------------------------------------------------------
    weight = _to_float(target_weight)
    try:
        reps = int(target_reps) if target_reps is not None else None
    except (TypeError, ValueError):
        reps = None
    if weight is None or weight <= 0 or reps is None or reps < 1:
        base["status"] = STATUS_NO_GOAL
        base["message_de"] = "Kein gültiges Stärke-Ziel gesetzt."
        return base
    required = estimate_1rm(weight, reps)
    if required is None:
        base["status"] = STATUS_NO_GOAL
        base["message_de"] = "Stärke-Ziel konnte nicht als e1RM geschätzt werden."
        return base
    base["required_e1rm"] = required

    # Wording: Auto-Ziele sind e1RM-äquivalent (reps=1) — "× 1 Wdh" wäre
    # unschön. user-Ziele behalten das gewohnte "X kg × Y Wdh"-Format.
    if goal_source == "auto":
        goal_word = "Auto-Ziel"
        goal_label = f"{weight:g} kg e1RM (nächstes Level)"
    else:
        goal_word = "Stärke-Ziel"
        goal_label = f"{weight:g} kg × {reps} Wdh"

    # --- Historie dieser Übung aufbereiten -------------------------------------
    strength_rows: list[tuple[datetime, dict[str, Any]]] = []
    for row in rows or []:
        if not _is_strength_row(row):
            continue
        dt = _parse_created_at(row.get("created_at"))
        if dt is not None:
            strength_rows.append((dt, row))
    strength_rows.sort(key=lambda item: item[0])

    current = _best_e1rm([row for _dt, row in strength_rows])
    base["current_e1rm"] = current
    if current is None:
        base["message_de"] = (
            f"{name}: Keine Trainings-Historie für diese Übung — "
            "keine Projektion statt Raten."
        )
        return base

    gap = required - current
    base["gap_kg"] = gap
    if gap <= 0:
        base["status"] = STATUS_ACHIEVED
        base["weeks_until_goal"] = 0.0
        base["sessions_until_goal"] = 0
        base["message_de"] = (
            f"{name}: {goal_word} erreicht (e1RM ~{current:.1f} kg deckt "
            f"{goal_label} ab)."
        )
        return base

    # --- Trend über Tages-Bestwerte (Least Squares) ------------------------------
    by_day: dict[str, list[float]] = {}
    for dt, row in strength_rows:
        est = estimate_1rm(row.get("weight"), row.get("reps"), rpe=row.get("rpe"))
        if est is None:
            continue
        by_day.setdefault(_day_key(dt), []).append(est)
    day_keys = sorted(by_day)
    distinct_days = len(day_keys)
    if distinct_days < cfg.min_exercise_days:
        base["status"] = STATUS_DATA_THIN
        base["message_de"] = (
            f"{name}: erst {distinct_days} Trainingstag(e) mit dieser Übung im "
            f"Fenster — für eine verlässliche Projektion werden "
            f"{cfg.min_exercise_days} Tage benötigt (aktuelles Ziel: "
            f"{goal_word} {goal_label}, Differenz {gap:.1f} kg e1RM)."
        )
        return base

    first_dt = _parse_created_at(day_keys[0])
    last_dt = _parse_created_at(day_keys[-1])
    if first_dt is None or last_dt is None:
        base["status"] = STATUS_DATA_THIN
        return base
    span_days = (last_dt - first_dt).total_seconds() / 86400.0
    if span_days < cfg.min_span_days:
        base["status"] = STATUS_DATA_THIN
        base["message_de"] = (
            f"{name}: Historie zu kurz ({span_days:.0f} Tage < "
            f"{cfg.min_span_days:.0f}) für einen Fortschritts-Trend."
        )
        return base

    points: list[tuple[float, float]] = []
    t0 = first_dt.timestamp()
    for day_key in day_keys:
        day_dt = _parse_created_at(day_key)
        if day_dt is None:
            continue
        t_days = (day_dt.timestamp() - t0) / 86400.0
        points.append((t_days, aggregate_e1rms(by_day[day_key], top_n=3)))
    slope_per_day = _least_squares_slope(points)
    if slope_per_day is None:
        base["status"] = STATUS_DATA_THIN
        base["message_de"] = f"{name}: Trend nicht berechenbar (konstante x-Werte)."
        return base
    weekly_gain = slope_per_day * 7.0
    base["weekly_gain_kg"] = weekly_gain
    if weekly_gain <= 0:
        base["status"] = STATUS_NO_PROGRESS
        base["message_de"] = (
            f"{name}: kein e1RM-Fortschritt ({weekly_gain:.2f} kg/Woche) — "
            "erst Progression aufbauen, dann wird projiziert."
        )
        return base

    # --- Frequenz dieser Übung -> Einheiten bis Ziel ------------------------------
    weeks_per_window = max(span_days, 1.0) / 7.0
    sessions_per_week = distinct_days / weeks_per_window
    base["sessions_per_week"] = sessions_per_week
    weeks_until = gap / weekly_gain
    sessions_until = max(1, math.ceil(weeks_until * sessions_per_week))
    long_horizon = weeks_until > cfg.long_horizon_weeks
    base["status"] = STATUS_PROJECTED
    base["weeks_until_goal"] = round(weeks_until, 1)
    base["sessions_until_goal"] = sessions_until
    base["long_horizon"] = long_horizon
    horizon_hint = (
        " — langer Zeitraum, Progression/Plan prüfen" if long_horizon else ""
    )
    base["message_de"] = (
        f"{name}: Noch ca. {sessions_until} Trainingseinheit(en) "
        f"(~{weeks_until:.1f} Wochen) bis zum {goal_word} {goal_label} — "
        f"bei aktueller Rate {weekly_gain:.1f} kg e1RM/Woche "
        f"({sessions_per_week:.1f} Übungstrainings/Woche){horizon_hint} "
        "(grobe Schätzung bei konstanter Rate)."
    )
    return base


# --------------------------------------------------------------------------- #
# Achse 2: Datenlage-Level pro User
# --------------------------------------------------------------------------- #

def project_data_basis(
    *,
    level: int,
    pattern: dict[str, Any],
    recent_sets: list[dict[str, Any]],
    now: Optional[datetime] = None,
    config: Optional[ProjectionConfig] = None,
) -> dict[str, Any]:
    """Project how many sessions remain until the next data-basis level.

    Lucas' Drei-Achsen-Modell: Level 1 -> 2 -> 3. Die Schwellen liegen in
    strength.DATA_QUALITY_L2/L3. Gebottelt wird aus den drei Engpässen
    (Wochen-Spanne, Trainingstage, Kraft-Sätze), umgerechnet mit der
    echten Frequenz aus ``recent_sets``.

    Returns (stabile Keys):
        {
          "status": "max_level"|"projected"|"inactive"|"blocked",
          "level": int, "next_level": int|None,
          "weeks": float|None, "sessions": int|None,
          "deficits": {"sets": int, "days": int, "weeks": float},
          "message_de": str,
        }
    """
    cfg = config or ProjectionConfig()
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    now_dt = now_dt.astimezone(timezone.utc)

    level = int(level or 1)
    if level < 1:
        level = 1
    base: dict[str, Any] = {
        "status": STATUS_INACTIVE,
        "level": level,
        "next_level": None,
        "weeks": None,
        "sessions": None,
        "deficits": {"sets": 0, "days": 0, "weeks": 0.0},
        "message_de": "",
    }

    if level >= 3:
        base["status"] = STATUS_MAX_LEVEL
        base["message_de"] = "Datenlage Level 3 erreicht — höchste Analyse-Stufe."
        return base

    thresholds = DATA_QUALITY_L2 if level == 1 else DATA_QUALITY_L3
    total_sets = int(pattern.get("total_sets") or 0)
    distinct_days = int(pattern.get("distinct_days") or 0)
    weeks_span = _to_float(pattern.get("weeks_span")) or 0.0

    # Regularitäts-Cap (Lucas' Level 3): CV > Cap deckelt auf Level 2 —
    # dann ist Regelmäßigkeit der EINZIGE Bottleneck, nicht der Umfang.
    # (LIVE-entdeckt 21.12.: Lucas' Level 2 stammt aus dem CV-Cap 1.62,
    # nicht aus fehlenden Sätzen/Tagen/Wochen.)
    reg_cv = _to_float(pattern.get("regularity_cv"))
    reg_capped = (
        level == 2
        and reg_cv is not None
        and reg_cv > DATA_QUALITY_L3_MAX_REGULARITY_CV
    )

    sets_def = max(0, int(thresholds["sets"]) - total_sets)
    days_def = max(0, int(thresholds["days"]) - distinct_days)
    weeks_def = max(0.0, float(thresholds["weeks"]) - weeks_span)
    base["deficits"] = {"sets": sets_def, "days": days_def, "weeks": round(weeks_def, 1)}

    # Echte Frequenz aus dem aktuellen Fenster (alle Metric-Typen = Trainingstag).
    day_keys = set()
    strength_sets = 0
    cutoff = now_dt.timestamp() - cfg.recent_window_days * 86400.0
    for row in recent_sets or []:
        dt = _parse_created_at(row.get("created_at"))
        if dt is None or dt.timestamp() < cutoff:
            continue
        day_keys.add(_day_key(dt))
        if _is_strength_row(row):
            strength_sets += 1
    freq_per_week = len(day_keys) / (cfg.recent_window_days / 7.0)
    sets_per_week = strength_sets / (cfg.recent_window_days / 7.0)

    if freq_per_week <= 0:
        cap_txt = (
            " Zusätzlich braucht Level 3 einen regelmäßigen Rhythmus "
            f"(CV ≤ {DATA_QUALITY_L3_MAX_REGULARITY_CV:.1f}; aktuell CV "
            f"{reg_cv:.2f}) — Umfang reicht schon, Regelmäßigkeit ist der Engpass."
            if reg_capped
            else ""
        )
        base["status"] = STATUS_INACTIVE
        base["message_de"] = (
            "Kein Training im aktuellen Fenster — Datenlage wächst nicht. "
            "Regelmäßig loggen, dann erscheint die Projektion." + cap_txt
        )
        return base

    # Bottleneck in Wochen: jede Engpass-Dimension separat umrechnen.
    bottleneck_weeks = weeks_def  # Kalender-Wachstum (Wochen-Spanne)
    if days_def > 0:
        bottleneck_weeks = max(bottleneck_weeks, days_def / freq_per_week)
    if sets_def > 0:
        if sets_per_week <= 0:
            base["status"] = STATUS_BLOCKED
            base["message_de"] = (
                f"Noch {sets_def} Kraft-Sätze bis Datenlage Level {level + 1} "
                "nötig — im aktuellen Fenster gibt es keine Kraft-Sätze. "
                "Kraft-Training loggen, dann wird projiziert."
            )
            return base
        bottleneck_weeks = max(bottleneck_weeks, sets_def / sets_per_week)

    if bottleneck_weeks <= 0:
        if reg_capped:
            # Umfang erfüllt, aber CV-Cap aktiv: nur Regelmäßigkeit kann
            # Level 3 öffnen — keine erfundene Session-Zahl.
            base["status"] = STATUS_BLOCKED
            base["next_level"] = level + 1
            base["message_de"] = (
                f"Level 3 braucht einen regelmäßigen Rhythmus "
                f"(CV ≤ {DATA_QUALITY_L3_MAX_REGULARITY_CV:.1f}; aktuell CV "
                f"{reg_cv:.2f}). Umfang reicht schon — nur Regelmäßigkeit ist "
                "der Engpass. Festere Intervalle senken den CV."
            )
            return base
        # Alle Deficits 0 — Level müsste eigentlich schon passt haben;
        # defensiv trotzdem eine honest-Antwort.
        base["status"] = STATUS_MAX_LEVEL if level >= 3 else STATUS_PROJECTED
        base["next_level"] = None if level >= 3 else level + 1
        base["weeks"] = 0.0
        base["sessions"] = 0
        base["message_de"] = "Keine Deficits mehr — Schwelle erreicht."
        return base

    sessions = max(1, math.ceil(bottleneck_weeks * freq_per_week))
    regularity_cv = _to_float(pattern.get("regularity_cv"))
    reg_hint = ""
    if level == 2 and regularity_cv is not None and regularity_cv > 1.0:
        reg_hint = (
            " Zusätzlich ist für Level 3 ein regelmäßiger Rhythmus nötig "
            "(CV ≤ 1.0) — Pausen glätten."
        )
    base["status"] = STATUS_PROJECTED
    base["next_level"] = level + 1
    base["weeks"] = round(bottleneck_weeks, 1)
    base["sessions"] = sessions
    base["message_de"] = (
        f"Noch ca. {sessions} Trainingseinheit(en) (~{bottleneck_weeks:.1f} "
        f"Wochen) bis Datenlage Level {level + 1} — Bottleneck: "
        f"{sets_def} Sätze / {days_def} Tage / {weeks_def:.1f} Wochen Deficit "
        f"bei {freq_per_week:.1f} Trainings/Woche.{reg_hint}"
    )
    return base


# --------------------------------------------------------------------------- #
# Top-Level-Bundle pro User-Lane
# --------------------------------------------------------------------------- #

def build_user_projections(
    *,
    level: int,
    pattern: dict[str, Any],
    recent_sets: list[dict[str, Any]],
    goals: dict[str, dict[str, Any]],
    auto_goals: Optional[dict[str, Any]] = None,
    exercise_names: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
    config: Optional[ProjectionConfig] = None,
) -> dict[str, Any]:
    """Build the full Phase-2c projection bundle for one user lane.

    Returns:
        {"strength_goals": {exercise_id: projection}, "data_basis": {...},
         "generated_at": iso}
    """
    cfg = config or ProjectionConfig()
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    now_dt = now_dt.astimezone(timezone.utc)

    names = exercise_names or {}
    by_exercise: dict[str, list[dict[str, Any]]] = {}
    for row in recent_sets or []:
        if not _is_strength_row(row):
            continue
        ex_id = str(row.get("exercise_id") or "").strip()
        if ex_id:
            by_exercise.setdefault(ex_id, []).append(row)

    strength_goals: dict[str, dict[str, Any]] = {}
    for ex_id, goal in sorted((goals or {}).items()):
        strength_goals[ex_id] = project_strength_goal(
            exercise_id=ex_id,
            exercise_name=names.get(ex_id, ex_id),
            target_weight=goal.get("target_weight"),
            target_reps=goal.get("target_reps"),
            goal_source="user",
            rows=by_exercise.get(ex_id, []),
            now=now_dt,
            config=cfg,
        )

    # --- Phase 3b: Auto-Ziele als Fallback ----------------------------------
    # Nur für Übungen ohne eigenes User-Ziel (User-Ziel gewinnt immer).
    # Auto-Ziele sind e1RM-äquivalent (Ratio × KG) -> target_reps=1 bedeutet
    # "der Zielwert IST der e1RM" (estimate_1rm: reps<=1 = Messwert).
    for ex_id, target in sorted((auto_goals or {}).items()):
        if ex_id in strength_goals:
            continue
        target_val = _to_float(target)
        if target_val is None or target_val <= 0:
            continue
        strength_goals[ex_id] = project_strength_goal(
            exercise_id=ex_id,
            exercise_name=names.get(ex_id, ex_id),
            target_weight=target_val,
            target_reps=1,
            goal_source="auto",
            rows=by_exercise.get(ex_id, []),
            now=now_dt,
            config=cfg,
        )

    data_basis = project_data_basis(
        level=level,
        pattern=pattern,
        recent_sets=recent_sets,
        now=now_dt,
        config=cfg,
    )

    return {
        "strength_goals": strength_goals,
        "data_basis": data_basis,
        "generated_at": now_dt.isoformat(),
    }