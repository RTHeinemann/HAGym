"""H4 (22.12.2026): Trendgewicht + Kompositions-Plausibilitaet.

Pure Functions (keine Home-Assistant-Imports).

Ziel: Ratio und Ziele nutzen den Trend statt der Momentaufnahme.
Waagenrauschen (Hose, Wasser, Tageszeit) verwischt ein einzelnes
Gewicht; der 7-Tage-Median stabilisiert die Ratio.

- ``trend_bodyweight``: Median der Gewichtsmessungen der letzten
  ``window_days`` (default 7) aus ``bodyweight_history``. Liegt keine
  Messung im Fenster, gilt der juengste bekannte Wert (ehrlich
  gekennzeichnet ueber ``trend_bodyweight_info``).
- ``check_composition_consistency``: Arithmetik-Check fuer
  InBody-Spotwerte (Fett-% + Muskelmasse gegen Gesamtgewicht).
  Warnungen, keine Blockade — Lucas' 75 kg / 20 % / 32 kg-Frage wird
  ein automatischer Hinweis statt stiller Inkonsistenz.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

__all__ = [
    "trend_bodyweight",
    "trend_bodyweight_info",
    "check_composition_consistency",
    "DEFAULT_TREND_WINDOW_DAYS",
]

DEFAULT_TREND_WINDOW_DAYS = 7


def _parse_dt(value: object) -> Optional[datetime]:
    """Parse a created_at/recorded_at value into an aware UTC datetime."""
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


def _row_weight(row: dict[str, Any]) -> Optional[float]:
    """Accept weight_kg (bodyweight_history) or value (body_metric_history)."""
    for key in ("weight_kg", "value"):
        raw = row.get(key)
        if raw is None:
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if val > 0:
            return val
    return None


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def trend_bodyweight_info(
    history: list[dict[str, Any]],
    now: Optional[datetime] = None,
    window_days: int = DEFAULT_TREND_WINDOW_DAYS,
) -> dict[str, Any]:
    """7-Tage-Trendgewicht (Median) mit Herkunfts-Info.

    Returns dict with:
    - ``trend_weight``: Median im Fenster, sonst juengster Wert, sonst None
    - ``samples``: Anzahl Messungen im Fenster (0 bei Fallback)
    - ``fallback_latest``: True, wenn kein Fensterwert vorlag und der
      juengste bekannte Wert verwendet wurde
    - ``latest``: juengster bekannter Wert (oder None)
    """
    if not history:
        return {
            "trend_weight": None,
            "samples": 0,
            "fallback_latest": False,
            "latest": None,
        }
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=int(window_days))

    parsed: list[tuple[datetime, float]] = []
    for row in history:
        if not isinstance(row, dict):
            continue
        weight = _row_weight(row)
        dt = _parse_dt(row.get("created_at") or row.get("recorded_at"))
        if weight is not None and dt is not None:
            parsed.append((dt, weight))
    if not parsed:
        return {
            "trend_weight": None,
            "samples": 0,
            "fallback_latest": False,
            "latest": None,
        }
    parsed.sort(key=lambda item: item[0])
    latest = parsed[-1][1]
    in_window = [weight for dt, weight in parsed if dt >= cutoff]
    if in_window:
        return {
            "trend_weight": round(_median(in_window), 2),
            "samples": len(in_window),
            "fallback_latest": False,
            "latest": latest,
        }
    return {
        "trend_weight": latest,
        "samples": 0,
        "fallback_latest": True,
        "latest": latest,
    }


def trend_bodyweight(
    history: list[dict[str, Any]],
    now: Optional[datetime] = None,
    window_days: int = DEFAULT_TREND_WINDOW_DAYS,
) -> Optional[float]:
    """7-Tage-Median-Gewicht (kg); Fallback = juengster bekannter Wert."""
    return trend_bodyweight_info(history, now=now, window_days=window_days)[
        "trend_weight"
    ]


def check_composition_consistency(
    bodyweight: Optional[float] = None,
    body_fat_pct: Optional[float] = None,
    muscle_mass_kg: Optional[float] = None,
) -> list[str]:
    """Arithmetik-Check fuer Körperkomposition. Rueckgabe: Warnstrings.

    Harte Unmoeglichkeiten (Muskelmasse > magere Masse, Fett-% > 100,
    Muskelmasse > Gesamtgewicht) werden als Warnung gemeldet — die
    Messung wird trotzdem gespeichert (Warnung, keine Blockade).
    Ohne Gesamtgewicht ist der Check nicht moeglich -> leere Liste.
    """
    warnings: list[str] = []
    try:
        bw = float(bodyweight) if bodyweight is not None else None
    except (TypeError, ValueError):
        bw = None
    if bw is None or bw <= 0:
        return warnings

    fat_pct: Optional[float] = None
    if body_fat_pct is not None:
        try:
            fat_pct = float(body_fat_pct)
        except (TypeError, ValueError):
            fat_pct = None
    muscle: Optional[float] = None
    if muscle_mass_kg is not None:
        try:
            muscle = float(muscle_mass_kg)
        except (TypeError, ValueError):
            muscle = None

    if fat_pct is not None:
        if fat_pct < 0 or fat_pct > 100:
            warnings.append(
                f"Körperfettdanteil {fat_pct:g} % liegt außerhalb von 0-100 %."
            )
        elif fat_pct > 60:
            warnings.append(
                f"Körperfettdanteil {fat_pct:g} % ist ungewöhnlich hoch — "
                "Messung plausibel?"
            )

    if muscle is not None:
        if muscle <= 0:
            warnings.append(f"Muskelmasse {muscle:g} kg ist nicht plausibel.")
        elif muscle > bw:
            warnings.append(
                f"Muskelmasse {muscle:g} kg überschreitet das "
                f"Gesamtgewicht ({bw:g} kg)."
            )
        elif fat_pct is not None and 0 <= fat_pct <= 100:
            fat_mass = bw * fat_pct / 100.0
            lean_mass = bw - fat_mass
            # 5 % Toleranz für Geräte-/Messrauschen.
            if muscle > lean_mass * 1.05:
                warnings.append(
                    f"Muskelmasse {muscle:g} kg ist größer als die magere "
                    f"Masse ({lean_mass:.1f} kg bei {bw:g} kg und "
                    f"{fat_pct:g} % Körperfett) — Werte passen "
                    f"arithmetisch nicht zusammen."
                )
    return warnings
