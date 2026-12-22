"""H8 (22.12.2026): Datenqualitaet — Plausibilitaet, Duplikate, Backdating.

Pure Functions (keine Home-Assistant-Imports).

Ziel: Falsche Eintraege erkennen, bevor sie Metriken vergiften.
- ``validate_set_range``: Gewicht/Wdh-Ranges (0 <= gewicht <= 500 kg,
  1 <= wdh <= 50). Gilt fuer save_set, update_set und
  add_set_to_workout — Happy-Path unveraendert.
- ``is_duplicate_set``: gleiches exercise_id + Gewicht + Wdh. wie der
  juengste Satz des Users innerhalb eines 60-s-Fensters -> als
  moegliches Doppeltippen melden (Warnung/Blockade auf Service-Ebene,
  hier nur die reine Erkennung).
- Backdating (created_at) ist ausschliesslich ueber update_set
  moeglich; save_set hat keinen created_at-Parameter. Der Aufruf wird
  im Coordinator auditiert geloggt.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .const import DUPLICATE_SET_WINDOW_SECONDS, MAX_REPS, MAX_SET_WEIGHT_KG

__all__ = [
    "validate_set_range",
    "is_duplicate_set",
    "MAX_REPS",
    "MAX_SET_WEIGHT_KG",
    "DUPLICATE_SET_WINDOW_SECONDS",
]


def validate_set_range(
    weight: Optional[float],
    reps: Optional[int],
) -> list[str]:
    """Plausibilitaets-Ranges fuer einen Satz. Rueckgabe: Fehlerstrings.

    ``None``-Werte werden uebersprungen (update_set: Feld unveraendert).
    """
    errors: list[str] = []
    if weight is not None:
        try:
            w = float(weight)
        except (TypeError, ValueError):
            return ["Weight must be a number."]
        if w < 0:
            errors.append("Weight must be >= 0.")
        elif w > MAX_SET_WEIGHT_KG:
            errors.append(
                f"Weight must be <= {MAX_SET_WEIGHT_KG:g} kg "
                f"(got {w:g} kg) — typo?"
            )
    if reps is not None:
        try:
            r = int(reps)
        except (TypeError, ValueError):
            return ["Reps must be an integer."]
        if r < 1:
            errors.append("Reps must be >= 1.")
        elif r > MAX_REPS:
            errors.append(f"Reps must be <= {MAX_REPS} (got {r}) — typo?")
    return errors


def _parse_dt(value: object) -> Optional[datetime]:
    """Parse a created_at value into an aware UTC datetime; None if bad."""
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


def is_duplicate_set(
    latest_row: Optional[dict[str, Any]],
    exercise_id: str,
    weight: float,
    reps: int,
    now: Optional[datetime] = None,
    window_seconds: int = DUPLICATE_SET_WINDOW_SECONDS,
) -> bool:
    """True, wenn ``latest_row`` (juengster Satz der Lane) denselben
    Satz innerhalb des Fensters beschreibt — moegliches Doppeltippen."""
    if not latest_row or not exercise_id:
        return False
    if str(latest_row.get("exercise_id") or "").strip() != str(exercise_id).strip():
        return False
    try:
        if float(latest_row.get("weight")) != float(weight):
            return False
        if int(latest_row.get("reps")) != int(reps):
            return False
    except (TypeError, ValueError):
        return False
    created = _parse_dt(latest_row.get("created_at"))
    if created is None:
        return False
    if now is None:
        now = datetime.now(timezone.utc)
    delta = now - created
    return timedelta(0) <= delta <= timedelta(seconds=window_seconds)
