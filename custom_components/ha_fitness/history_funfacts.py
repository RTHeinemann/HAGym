"""Phase 3a.1: persönliche-Historie-Funfacts (pure functions, keine HA-Abhängigkeit).

Lucas-Design 21.12.2026: Motivations-Funfacts sollen PERSÖNLICH sein, nicht
wettkampf-motivierend. Vergleichsbasis ist immer die EIGENE Historie des
Users — nie Normwerte, nie andere Leute.

Ehrlich by design (Projekt-Regel):
- Keine Funfacts ohne Datenbasis (Gating unten).
- ``since_start_pct`` bleibt None, wenn die Übung noch keine zwei
  unterschiedlichen Trainingstage hat — dann wird NICHT gerundet/geschätzt.
- Negative Entwicklung wird nicht weggebuscht, sondern neutral benannt.

Eingabe sind die kompletten ``set_logs``-Zeilen eines Users (Reihenfolge
egal, das Modul sortiert nach ``created_at``):
``{exercise_id, weight, reps, rpe, metric_type, created_at}``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from .strength import estimate_1rm

# Gating-Schwellen (Modul-Konstanten, bewusst einfach — keine Config-Flut).
MIN_DISTINCT_DAYS_FOR_PROGRESS = 2  # unterhalb: kein seit-start-% (ehrlich)


def _fmt_de(value: float, decimals: int = 1) -> str:
    """Deutsch formatieren: Punkt -> Komma, Tausender mit Punkt."""
    s = f"{value:,.{decimals}f}"
    # US-Format "1,234.5" -> DE-Format "1.234,5"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _fmt_weight(value: float) -> str:
    """Gewicht deutsch: ganze Zahl ohne Komma, sonst 1 Nachkommastelle."""
    if float(value).is_integer():
        return f"{int(value)}"
    return _fmt_de(float(value), 1)


def _day_of(created_at: object) -> str:
    """UTC-ISO-Stempel -> Tag (YYYY-MM-DD). Leer bei ungültigem Wert."""
    if not created_at:
        return ""
    s = str(created_at)
    if len(s) < 10:
        return ""
    try:
        datetime.fromisoformat(s[:10])
    except ValueError:
        return ""
    return s[:10]


def _parse_day(day: str) -> Optional[datetime]:
    if not day:
        return None
    try:
        return datetime.fromisoformat(day)
    except ValueError:
        return None


def _exercise_stats(
    rows: list[dict[str, Any]], name: str
) -> dict[str, Any]:
    """Aggregiert die Zeilen EINER Übung zu Historie-Fakten."""
    # Nach Tag gruppieren (UTC-Kalendertage, gleiche Konvention wie
    # async_get_user_training_pattern).
    by_day: dict[str, list[dict[str, Any]]] = {}
    pb: Optional[dict[str, Any]] = None  # schwerste Serie (Gewicht, dann Wdh)
    for row in rows:
        day = _day_of(row.get("created_at"))
        if day:
            by_day.setdefault(day, []).append(row)
        weight = row.get("weight")
        reps = row.get("reps")
        try:
            w = float(weight) if weight is not None else None
        except (TypeError, ValueError):
            w = None
        try:
            r = int(reps) if reps is not None else None
        except (TypeError, ValueError):
            r = None
        if w is not None and w > 0 and r is not None and r > 0:
            if pb is None or w > pb["weight"] or (
                w == pb["weight"] and r > pb["reps"]
            ):
                pb = {"weight": w, "reps": r, "day": day}

    days_sorted = sorted(by_day.keys())
    sessions = len(days_sorted)
    first_day = days_sorted[0] if days_sorted else ""
    last_day = days_sorted[-1] if days_sorted else ""

    # Erstes Trainingstag der Übung: e1RM des ersten Tages (Durchschnitt
    # der e1RM-Werte der Serie dort; reps<=1 => Messwert via estimate_1rm).
    first_e1rm: Optional[float] = None
    if first_day:
        first_rows = by_day.get(first_day) or []
        values = [
            v
            for v in (estimate_1rm(r.get("weight"), r.get("reps"), rpe=r.get("rpe")) for r in first_rows)
            if v is not None
        ]
        if values:
            first_e1rm = sum(values) / len(values)

    # Aktueller Stand: e1RM des letzten Trainingstags (gleiche Logik).
    current_e1rm: Optional[float] = None
    if last_day:
        last_rows = by_day.get(last_day) or []
        values = [
            v
            for v in (estimate_1rm(r.get("weight"), r.get("reps"), rpe=r.get("rpe")) for r in last_rows)
            if v is not None
        ]
        if values:
            current_e1rm = sum(values) / len(values)

    # Gating: seit-start-% nur ab MIN_DISTINCT_DAYS_FOR_PROGRESS Tagen.
    since_start_pct: Optional[float] = None
    if (
        sessions >= MIN_DISTINCT_DAYS_FOR_PROGRESS
        and first_e1rm is not None
        and first_e1rm > 0
        and current_e1rm is not None
    ):
        since_start_pct = (current_e1rm - first_e1rm) / first_e1rm * 100.0

    pb_e1rm: Optional[float] = None
    if pb is not None:
        pb_e1rm = estimate_1rm(pb["weight"], pb["reps"], rpe=pb.get("rpe"))

    # --- Funfact-Strings (deutsch, ehrlich) ------------------------------
    funfacts: list[str] = []
    if since_start_pct is not None:
        pct_txt = _fmt_de(abs(since_start_pct), 1)
        if since_start_pct >= 0:
            funfacts.append(
                f"💪 {name}: e1RM +{pct_txt} % seit deinem ersten "
                f"Trainingstag ({_de_date(first_day)})."
            )
        else:
            funfacts.append(
                f"📉 {name}: aktuell {pct_txt} % unter deinem ersten "
                f"Trainingstag ({_de_date(first_day)}) — Zeit gegen die "
                f"eigene Uhr."
            )
    if pb is not None:
        weight_txt = _fmt_weight(pb["weight"])
        e1rm_txt = _fmt_de(pb_e1rm, 1) if pb_e1rm is not None else "—"
        funfacts.append(
            f"🏋️ {name}: deine schwerste Serie bisher — {weight_txt} kg × "
            f"{pb['reps']} (e1RM {e1rm_txt} kg, {_de_date(pb['day'] or '')})."
        )

    return {
        "exercise_name": name,
        "first_day": first_day or None,
        "last_day": last_day or None,
        "sessions": sessions,
        "first_e1rm": first_e1rm,
        "current_e1rm": current_e1rm,
        "since_start_pct": since_start_pct,
        "pb": pb,
        "pb_e1rm": pb_e1rm,
        "funfacts": funfacts,
    }


def _de_date(day: str) -> str:
    """YYYY-MM-DD -> DD.MM.YYYY (deutsch, für Funfact-Strings)."""
    if not day or len(day) < 10:
        return ""
    try:
        datetime.fromisoformat(day)
    except ValueError:
        return day
    y, m, d = day.split("-")[:3]
    return f"{d}.{m}.{y}"


def build_history_funfacts(
    user_sets: list[dict[str, Any]],
    exercise_names: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Baut das Phase-3a.1-Funfact-Päckchen für EINEN User-Lane.

    ``user_sets``: alle ``set_logs``-Zeilen des Users (beliebige Reihenfolge).
    ``exercise_names``: optional {exercise_id: Anzeigename}; unbekannte IDs
    fallen auf die ID zurück. ``now``: Zeitstempel für generated_at (Testbarkeit).

    Rückgabe-Form::

        {
          "generated_at": iso|None,
          "user_facts": [str, ...],          # user-level (erster Tag, Tage)
          "by_exercise": {
              exercise_id: {
                  "exercise_name": str,
                  "first_day"/"last_day": "YYYY-MM-DD"|None,
                  "sessions": int,
                  "first_e1rm"/"current_e1rm": float|None,
                  "since_start_pct": float|None,   # None = Datenlage zu dünn
                  "pb": {weight,reps,day}|None, "pb_e1rm": float|None,
                  "funfacts": [str, ...],
              }, ...
          },
        }
    """
    names = exercise_names or {}
    rows_by_exercise: dict[str, list[dict[str, Any]]] = {}
    all_days: set[str] = set()
    for row in user_sets or []:
        ex_id = str(row.get("exercise_id") or "").strip()
        if not ex_id:
            continue
        rows_by_exercise.setdefault(ex_id, []).append(row)
        day = _day_of(row.get("created_at"))
        if day:
            all_days.add(day)

    by_exercise: dict[str, dict[str, Any]] = {}
    for ex_id, rows in rows_by_exercise.items():
        name = names.get(ex_id) or ex_id
        by_exercise[ex_id] = _exercise_stats(rows, name)

    user_facts: list[str] = []
    days_sorted = sorted(all_days)
    if days_sorted:
        user_facts.append(
            f"📅 Erster Trainingstag: {_de_date(days_sorted[0])} — "
            f"seitdem {len(days_sorted)} Trainingstage im Log." 
        )

    generated_at = (now or datetime.now(timezone.utc)).isoformat()
    return {
        "generated_at": generated_at,
        "user_facts": user_facts,
        "by_exercise": by_exercise,
    }
