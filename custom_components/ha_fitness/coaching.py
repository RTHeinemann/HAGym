"""Phase 2b — Coaching-Vorschlags-Engine (Pure Functions, keine HA-Imports).

Regel-Engine, die aus Trainings-Datenlage + Satzhistorie + Zielen konkrete
Vorschläge ableitet. Antwort auf Lucas' Frage (20.12.): "Was mache ich falsch,
wenn ich keinen Trainingserfolg nach Wochen habe? Zu wenig Trainings, zu wenig
Reize, zu wenig Gewicht?"

Design-Grundsätze:
- **Pure functions**: Input ist ein flaches Daten-Bundle, Output eine Liste
  von Suggestion-Dicts. Kein HA-Import, keine I/O — dadurch 100% testbar.
- **Stabile IDs**: jede Suggestion hat eine snake_case ``id`` (z.B.
  ``frequency_low``, ``stagnation_bench_press``), an die Automationen
  ankoppeln können, ohne dass sich Messages ändern.
- **Datenlage-Gating** (Lucas' Level 1/2/3, Schwellen freigegeben 20.12.):
  Level 1 = blinde/generische Rhythmus-Hinweise; Level 2 = datenbasierte
  Einzelforschläge (Stagnation, Umfang, Ziel-Abstand); Level 3 = Muster
  (relative Stärke-Profile).
- **Kein Raten**: Regeln feuern nur, wenn die Daten das herbieten. Fehlt
  die Grundlage (z.B. kein e1RM-Baseline), gibt es keine Suggestion statt
  einer erfundenen.

Suggestion-Format (stable contract):
    {
        "id": str,            # snake_case, stabil für Automationen
        "severity": "warning" | "info",
        "category": str,      # frequency|regularity|volume|progression|goal|data|strength_profile
        "message_de": str,    # menschenlesbar (Deutsch)
        "params": dict,       # maschinenlesbare Details
    }
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .strength import estimate_1rm, relative_strength_level

# Severity-Sortierung: warnings vor infos.
SEVERITY_ORDER = {"warning": 0, "info": 1}

# Kategorie-Konstanten (stabil für Automationen/Dashboards).
CAT_FREQUENCY = "frequency"
CAT_REGULARITY = "regularity"
CAT_VOLUME = "volume"
CAT_PROGRESSION = "progression"
CAT_GOAL = "goal"
CAT_DATA = "data"
CAT_STRENGTH_PROFILE = "strength_profile"
CAT_PROJECTION = "projection"
CAT_LOAD = "load"
CAT_RECOVERY = "recovery"


@dataclass(frozen=True)
class CoachingConfig:
    """Tunable thresholds. Defaults = lucas-freigegebene Werte (20.12.).

    - ``target_sessions_per_week``: Sweet Spot aus der Ziel-Szenario-
      Simulation (3×/Woche).
    - ``regularity_cv_max``: gleicher Schwellen wie der Level-3-Cap in
      strength.DATA_QUALITY_L3_MAX_REGULARITY_CV.
    - ``min_sets_28d``: untere Umfangsgrenze pro 28 Tagen (~6 Sätze/Woche;
      orientiert an den freigegebenen L2-Schwellen 30 Sätze/4 Wochen).
    - ``stagnation_min_sessions``: Mindest-Sessions pro Übung im Fenster,
      damit Stagnation überhaupt aussagekräftig ist.
    """

    target_sessions_per_week: float = 3.0
    regularity_cv_max: float = 1.0
    min_sets_28d: int = 24
    stagnation_min_sessions: int = 3
    recent_window_days: int = 28
    baseline_window_days: int = 56
    stagnation_max_report: int = 3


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
    """Best estimated 1RM over rows (same convention as storage: Epley,
    reps<=1 = gemessener 1RM). None when no row yields an estimate."""
    best: Optional[float] = None
    for row in rows:
        est = estimate_1rm(row.get("weight"), row.get("reps"), rpe=row.get("rpe"))
        if est is not None and (best is None or est > best):
            best = est
    return best


def _suggestion(
    sid: str, severity: str, category: str, message_de: str, params: dict[str, Any]
) -> dict[str, Any]:
    return {
        "id": sid,
        "severity": severity,
        "category": category,
        "message_de": message_de,
        "params": params,
    }


def generate_coaching_suggestions(
    *,
    level: int,
    pattern: dict[str, Any],
    recent_sets: list[dict[str, Any]],
    goals: dict[str, dict[str, Any]],
    bodyweight: Optional[float] = None,
    exercise_names: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
    config: Optional[CoachingConfig] = None,
    projections: Optional[dict[str, Any]] = None,
    load_status: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Generate coaching suggestions for one user lane.

    Args:
        level: Datenlage-Level 1-3 (strength.data_quality_level).
        pattern: {"weeks_span", "distinct_days", "total_sets",
            "regularity_cv"} — globale Trainingshistorie-Aggregat.
        recent_sets: Satzeilen (list[dict]) mit keys created_at, exercise_id,
            weight, reps, metric_type — bereits auf das Baseline-Fenster
            begrenzt (Coordinator liefert >= now-baseline_window_days).
        goals: {exercise_id: {"target_weight", "target_reps"}} — Stärke-Ziele.
        bodyweight: aktuelles Körpergewicht (für relative Stärke, Level 3).
        exercise_names: {exercise_id: Anzeigename} für Messages.
        now: Referenzzeit (UTC); Default = jetzt.
        config: Schwellen-Overrides.
        projections: Optionales Phase-2c-Projektions-Bundle
            (projection.build_user_projections). Wenn übergeben, werden
            daraus Projektions-Vorschläge abgeleitet (Kategorie
            "projection" bzw. Datenlage-Fortschritt).

    Returns:
    Liste von Suggestion-Dicts, sortiert nach Severity (warnings zuerst),
    dann ID — deterministisch.
    """
    cfg = config or CoachingConfig()
    names = exercise_names or {}
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    now_dt = now_dt.astimezone(timezone.utc)

    level = int(level or 1)
    if level < 1:
        level = 1

    # --- Rohdaten aufbereiten -------------------------------------------------
    parsed: list[tuple[datetime, dict[str, Any]]] = []
    for row in recent_sets or []:
        dt = _parse_created_at(row.get("created_at"))
        if dt is not None:
            parsed.append((dt, row))
    parsed.sort(key=lambda item: item[0])

    cutoff_recent = now_dt - timedelta(days=cfg.recent_window_days)
    cutoff_baseline = now_dt - timedelta(days=cfg.baseline_window_days)

    recent_rows = [row for dt, row in parsed if dt >= cutoff_recent]
    baseline_rows = [row for dt, row in parsed if cutoff_baseline <= dt < cutoff_recent]

    # Trainingstage (UTC-Kalendertage) im 28-Tage-Fenster — alle Metric-Typen:
    # ein Trainingstag ist ein Trainingstag (auch Cardio).
    recent_day_keys = {_day_key(dt) for dt, row in parsed if dt >= cutoff_recent}
    days_28d = len(recent_day_keys)
    sessions_per_week = days_28d / (cfg.recent_window_days / 7.0)

    strength_rows_28d = [
        row for row in recent_rows if str(row.get("metric_type") or "strength") == "strength"
    ]
    sets_28d = len(strength_rows_28d)

    # Übung -> Sätze (28-Tage-Fenster), für Stagnation (L2+) und
    # relative Stärke (L3). Unbedingt definieren, nicht nur in L2-Zweigen.
    by_exercise: dict[str, list[dict[str, Any]]] = {}
    for row in strength_rows_28d:
        ex_id = str(row.get("exercise_id") or "").strip()
        if ex_id:
            by_exercise.setdefault(ex_id, []).append(row)

    cv = _to_float(pattern.get("regularity_cv")) if pattern else None
    distinct_days_total = int(pattern.get("distinct_days") or 0) if pattern else 0

    # Tage seit letztem Training (Rhythmus-Fakt, niveau-unabhängig).
    # Fallback auf pattern.last_at: wenn die letzte Sitzung außerhalb des
    # 56-Tage-Fensters liegt, liefern die recent_sets kein Signal.
    last_dt = max((dt for dt, _ in parsed), default=None)
    pattern_last = _parse_created_at(pattern.get("last_at")) if pattern else None
    if pattern_last is not None and (last_dt is None or pattern_last > last_dt):
        last_dt = pattern_last
    days_since_last: Optional[float] = None
    if last_dt is not None:
        days_since_last = (now_dt - last_dt).total_seconds() / 86400.0

    suggestions: list[dict[str, Any]] = []

    # --- Regel: Datenlage dünn (nur Level 1 — blinder Modus) ----------------------
    if level <= 1:
        suggestions.append(
            _suggestion(
                "data_thin",
                "info",
                CAT_DATA,
                "Datenlage Level 1 — noch keine verlässliche Basis für datenbasierte "
                "Vorschläge. Konsequent loggen: Level 2 ab 4 Wochen / 8 Trainingstagen / "
                "30 Sätzen.",
                {"level": 1},
            )
        )

    # --- Regel: Detraining-Risiko (lange Pause) -----------------------------------
    if days_since_last is not None and days_since_last > 10:
        suggestions.append(
            _suggestion(
                "detraining_risk",
                "warning" if level >= 2 else "info",
                CAT_FREQUENCY,
                f"{days_since_last:.0f} Tage seit letztem Training — lange Pause bremst "
                "den Fortschritt (Detraining). Wiedereinstieg: 3×/Woche, Gewichte "
                "modest (85-90 % des letzten Standes).",
                {"days_since_last": round(days_since_last, 1)},
            )
        )

    # --- Regel: Frequenz zu niedrig (Rhythmus-Fakt ist niveau-unabhängig) ---------
    target_days = cfg.target_sessions_per_week * (cfg.recent_window_days / 7.0)
    if days_28d > 0 and days_28d < target_days:
        suggestions.append(
            _suggestion(
                "frequency_low",
                "warning" if level >= 2 else "info",
                CAT_FREQUENCY,
                f"Nur {sessions_per_week:.1f} Trainings pro Woche (letzte 28 Tage: "
                f"{days_28d} Tage). Ziel: {cfg.target_sessions_per_week:.0f}×/Woche — "
                "Konsistenz ist der stärkste Krafttreiber.",
                {
                    "days_28d": days_28d,
                    "sessions_per_week": round(sessions_per_week, 2),
                    "target": cfg.target_sessions_per_week,
                },
            )
        )

    # --- Regel: unregelmäßiger Rhythmus ------------------------------------------
    if cv is not None and distinct_days_total >= 4 and cv > cfg.regularity_cv_max:
        suggestions.append(
            _suggestion(
                "regularity_irregular",
                "warning" if level >= 2 else "info",
                CAT_REGULARITY,
                f"Unregelmäßiger Rhythmus (CV {cv:.2f} > {cfg.regularity_cv_max:.1f}) — "
                "Pausen schwanken stark. Fester Rhythmus schlägt Frequenz.",
                {"regularity_cv": round(cv, 2), "threshold": cfg.regularity_cv_max},
            )
        )

    # --- Regel: Konsistenz gut (positives Feedback, nur wenn-target erreicht) -------
    if days_28d >= target_days and (cv is None or cv <= cfg.regularity_cv_max):
        cv_txt = f", CV {cv:.2f}" if cv is not None else ""
        suggestions.append(
            _suggestion(
                "consistency_good",
                "info",
                CAT_REGULARITY,
                f"Sehr konsequent: {sessions_per_week:.1f} Trainings pro Woche{cv_txt}. "
                "So weiter — Konsistenz + Progression ist der schnellste Weg zum Ziel.",
                {
                    "days_28d": days_28d,
                    "sessions_per_week": round(sessions_per_week, 2),
                    "regularity_cv": round(cv, 2) if cv is not None else None,
                },
            )
        )

    if level >= 2:
        # --- Regel: Wochenumfang zu niedrig ---------------------------------------
        if sets_28d < cfg.min_sets_28d:
            per_week = sets_28d / (cfg.recent_window_days / 7.0)
            suggestions.append(
                _suggestion(
                    "volume_low",
                    "info",
                    CAT_VOLUME,
                    f"Umfang niedrig: {sets_28d} Kraft-Sätze in 28 Tagen "
                    f"({per_week:.1f}/Woche). Für progressiven Aufbau ist das meist "
                    "zu wenig Reiz.",
                    {"sets_28d": sets_28d, "min_sets_28d": cfg.min_sets_28d},
                )
            )

        # --- Regel: Stagnation pro Übung (e1RM ohne Fortschritt) ---------------------
        stagnant: list[tuple[int, str, dict[str, Any]]] = []
        for ex_id, rows in by_exercise.items():
            if len(rows) < cfg.stagnation_min_sessions:
                continue
            recent_best = _best_e1rm(rows)
            base_best = _best_e1rm([r for r in baseline_rows if str(r.get("exercise_id") or "").strip() == ex_id])
            if recent_best is None or base_best is None:
                continue  # keine Vergleichsbasis -> kein Raten
            if recent_best <= base_best:
                stagnant.append((len(rows), ex_id, {"recent": recent_best, "baseline": base_best}))
        stagnant.sort(key=lambda item: (-item[0], item[1]))
        for session_count, ex_id, vals in stagnant[: cfg.stagnation_max_report]:
            name = names.get(ex_id, ex_id)
            suggestions.append(
                _suggestion(
                    f"stagnation_{ex_id}",
                    "warning",
                    CAT_PROGRESSION,
                    f"{name}: kein e1RM-Fortschritt ({vals['baseline']:.1f} kg Basis → "
                    f"{vals['recent']:.1f} kg letzte 2 Wochen) bei {session_count} Sätzen "
                    "im Monat. Gewicht/Reize steigern oder Deload-Phase prüfen.",
                    {
                        "exercise_id": ex_id,
                        "exercise_name": name,
                        "best_e1rm_recent": round(vals["recent"], 1),
                        "best_e1rm_baseline": round(vals["baseline"], 1),
                        "sets_28d": session_count,
                    },
                )
            )

        # --- Regel: Ziel-Abstand (Stärke-Ziele) ------------------------------------
        for ex_id, goal in sorted((goals or {}).items()):
            target_weight = _to_float(goal.get("target_weight"))
            target_reps_raw = goal.get("target_reps")
            try:
                target_reps = int(target_reps_raw) if target_reps_raw is not None else None
            except (TypeError, ValueError):
                target_reps = None
            if target_weight is None or target_reps is None or target_weight <= 0 or target_reps <= 0:
                continue
            required = estimate_1rm(target_weight, target_reps)
            if required is None:
                continue
            ex_rows = [
                r for r in strength_rows_28d + baseline_rows
                if str(r.get("exercise_id") or "").strip() == ex_id
            ]
            current = _best_e1rm(ex_rows)
            name = names.get(ex_id, ex_id)
            if current is None:
                continue  # keine Historie für diese Übung -> kein Raten
            gap = required - current
            if gap > 0:
                suggestions.append(
                    _suggestion(
                        f"goal_gap_{ex_id}",
                        "info",
                        CAT_GOAL,
                        f"Stärke-Ziel {name}: {target_weight:g} kg × {target_reps} Wdh "
                        f"= e1RM ~{required:.1f} kg — aktuell ~{current:.1f} kg "
                        f"(Differenz {gap:.1f} kg).",
                        {
                            "exercise_id": ex_id,
                            "exercise_name": name,
                            "target_weight": target_weight,
                            "target_reps": target_reps,
                            "required_e1rm": round(required, 1),
                            "current_e1rm": round(current, 1),
                            "gap_kg": round(gap, 1),
                        },
                    )
                )
            else:
                suggestions.append(
                    _suggestion(
                        f"goal_achieved_{ex_id}",
                        "info",
                        CAT_GOAL,
                        f"Stärke-Ziel {name} erreicht: e1RM ~{current:.1f} kg deckt "
                        f"{target_weight:g} kg × {target_reps} Wdh ab. Neues Ziel setzen "
                        "oder Gewicht/Reize steigern.",
                        {
                            "exercise_id": ex_id,
                            "exercise_name": name,
                            "target_weight": target_weight,
                            "target_reps": target_reps,
                            "current_e1rm": round(current, 1),
                        },
                    )
                )

    if level >= 3:
        # --- Regel: relative Stärke Schwachpunkt (Level 3 = Muster-Ebene) -----------
        # Nur Übungen mit ausreichenden Sessions zählen (sonst verzerrt 1 Satz das Profil).
        bw = _to_float(bodyweight)
        if bw is not None and bw > 0:
            ratios: list[tuple[float, str, float]] = []
            for ex_id, rows in by_exercise.items():
                if len(rows) < cfg.stagnation_min_sessions:
                    continue
                best = _best_e1rm(rows)
                if best is None:
                    continue
                ratios.append((best / bw, ex_id, best))
            if ratios:
                ratios.sort(key=lambda item: (item[0], item[1]))
                ratio, ex_id, best = ratios[0]
                tier = relative_strength_level(best, bw) or "unbekannt"
                name = names.get(ex_id, ex_id)
                suggestions.append(
                    _suggestion(
                        "relative_strength_focus",
                        "info",
                        CAT_STRENGTH_PROFILE,
                        f"Relative Stärke am schwächsten: {name} "
                        f"(e1RM {best:.1f} kg = {ratio:.2f}× Körpergewicht, Stufe: {tier}). "
                        "Hier ist das größte Potenzial.",
                        {
                            "exercise_id": ex_id,
                            "exercise_name": name,
                            "best_e1rm": round(best, 1),
                            "bodyweight": bw,
                            "ratio": round(ratio, 2),
                            "tier": tier,
                        },
                    )
                )

    # --- Phase 2c: Projektion "noch X Trainings bis Ziel" ------------------------
    # Eigene Engine (projection.py) hat bereits gegatet; hier nur die
    # Vorschlags-Kanäle füllen, damit Automationen denselben Stream
    # (Suggestion-Liste) für Ziel- und Datenlage-Fortschritt nutzen können.
    if projections:
        strength_goal_projections = projections.get("strength_goals") or {}
        for ex_id, proj in sorted(strength_goal_projections.items()):
            if not isinstance(proj, dict) or proj.get("status") != "projected":
                continue
            suggestions.append(
                _suggestion(
                    f"projection_{ex_id}",
                    "info",
                    CAT_PROJECTION,
                    str(proj.get("message_de") or ""),
                    {
                        "exercise_id": ex_id,
                        "exercise_name": proj.get("exercise_name") or ex_id,
                        "sessions_until_goal": proj.get("sessions_until_goal"),
                        "weeks_until_goal": proj.get("weeks_until_goal"),
                        "weekly_gain_kg": proj.get("weekly_gain_kg"),
                        "sessions_per_week": proj.get("sessions_per_week"),
                        "target_weight": proj.get("target_weight"),
                        "target_reps": proj.get("target_reps"),
                        "current_e1rm": proj.get("current_e1rm"),
                        "required_e1rm": proj.get("required_e1rm"),
                        "gap_kg": proj.get("gap_kg"),
                        "long_horizon": bool(proj.get("long_horizon")),
                    },
                )
            )
        data_basis = projections.get("data_basis")
        if isinstance(data_basis, dict) and data_basis.get("status") == "projected":
            suggestions.append(
                _suggestion(
                    "data_basis_progress",
                    "info",
                    CAT_DATA,
                    str(data_basis.get("message_de") or ""),
                    {
                        "level": data_basis.get("level"),
                        "next_level": data_basis.get("next_level"),
                        "sessions": data_basis.get("sessions"),
                        "weeks": data_basis.get("weeks"),
                        "deficits": data_basis.get("deficits"),
                    },
                )
            )

    # --- H3: Belastungssteuerung (ACWR / Landmarks / Deload) ----------------------
    if isinstance(load_status, dict) and load_status.get("status") == "ok":
        zone = load_status.get("zone")
        acwr_value = load_status.get("acwr")
        if zone == "spike":
            suggestions.append(
                _suggestion(
                    "load_spike",
                    "warning",
                    CAT_LOAD,
                    f"Belastungssprung: ACWR {acwr_value} (Spike-Zone > 1.5) — "
                    "das aktuelle Volumen ist deutlich über dem 28-Tage-Durchschnitt. "
                    "Tempo drosseln statt weiter zu steigern.",
                    {"acwr": acwr_value, "zone": zone},
                )
            )
        elif zone == "elevated":
            suggestions.append(
                _suggestion(
                    "load_elevated",
                    "info",
                    CAT_LOAD,
                    f"ACWR {acwr_value} (erhöhte Zone 1.3-1.5) — Belastung steigt "
                    "über dem gewohnten Niveau. Entwicklung beobachten.",
                    {"acwr": acwr_value, "zone": zone},
                )
            )
        if load_status.get("deload_suggested"):
            suggestions.append(
                _suggestion(
                    "deload_suggested",
                    "info",
                    CAT_RECOVERY,
                    "Belastung steigt, Stärke stagniert — eine Erholungswoche "
                    "(Deload, ~40-60 % Volumen) kann den Fortschritt wieder freischalten.",
                    {"acwr": acwr_value, "zone": zone},
                )
            )
        low_groups = load_status.get("landmark_low_groups") or []
        if low_groups:
            suggestions.append(
                _suggestion(
                    "volume_landmark_low",
                    "info",
                    CAT_VOLUME,
                    "Weniger als 10 primäre Sätze diese Woche für: "
                    + ", ".join(str(g) for g in low_groups)
                    + " (Landmark 10-20 primäre Sätze/Woche).",
                    {"groups": list(low_groups)},
                )
            )

    # --- Sortierung: warnings zuerst, dann ID (deterministisch) ---------------------
    suggestions.sort(key=lambda s: (SEVERITY_ORDER.get(s["severity"], 9), s["id"]))
    return suggestions
