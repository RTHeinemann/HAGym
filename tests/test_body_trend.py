"""H4 (22.12.2026): Trendgewicht (7-Tage-Median) + Kompositions-Check.

Pins:
- trend_bodyweight: Median im 7-Tage-Fenster (Waagenrauschen -> stabil),
  Fallback auf juengsten Wert ohne Fensterwert, None ohne Historie.
- check_composition_consistency: Lucas-Beispiel 75 kg / 20 % / 32 kg
  arithmetisch ok; Muskelmasse > magere Masse -> Warnung; Fett-% > 100
  -> Warnung; ohne Gewicht kein Check.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.body_trend import (
    check_composition_consistency,
    trend_bodyweight,
    trend_bodyweight_info,
)

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def _hist(*values_with_days):
    """(days_ago, weight) -> bodyweight_history rows (newest first ok)."""
    return [
        {
            "weight_kg": w,
            "created_at": (NOW - timedelta(days=d)).isoformat(),
        }
        for d, w in values_with_days
    ]


def test_trend_bodyweight_median_window():
    # Waagenrauschen: 76.8, 77.4, 76.2, 77.0 in 7 Tagen -> Median 76.9.
    hist = _hist((0, 76.8), (1, 77.4), (2, 76.2), (3, 77.0))
    assert trend_bodyweight(hist, now=NOW) == 76.9


def test_trend_bodyweight_ignores_old_values():
    hist = _hist((0, 80.0), (10, 70.0), (20, 70.0))
    assert trend_bodyweight(hist, now=NOW) == 80.0
    info = trend_bodyweight_info(hist, now=NOW)
    assert info["samples"] == 1
    assert info["fallback_latest"] is False


def test_trend_bodyweight_fallback_latest():
    hist = _hist((10, 75.5), (20, 74.0))
    info = trend_bodyweight_info(hist, now=NOW)
    assert info["trend_weight"] == 75.5
    assert info["samples"] == 0
    assert info["fallback_latest"] is True


def test_trend_bodyweight_empty():
    assert trend_bodyweight([], now=NOW) is None
    assert trend_bodyweight_info([], now=NOW)["latest"] is None


def test_trend_bodyweight_accepts_value_key():
    hist = [{"value": 79.0, "recorded_at": (NOW - timedelta(days=1)).isoformat()}]
    assert trend_bodyweight(hist, now=NOW) == 79.0


def test_composition_lucas_example_plausible():
    # 75 kg, 20 % Fett -> Fett 15 kg, magere Masse 60 kg; Muskelmasse 32 kg < 60.
    assert check_composition_consistency(75.0, 20.0, 32.0) == []


def test_composition_muscle_above_lean_mass_warns():
    # 75 kg, 20 % -> magere Masse 60 kg; 65 kg Muskelmasse unmoeglich.
    warnings = check_composition_consistency(75.0, 20.0, 65.0)
    assert len(warnings) == 1
    assert "magere Masse" in warnings[0]


def test_composition_fat_pct_out_of_range():
    assert check_composition_consistency(75.0, 120.0, None)
    assert check_composition_consistency(75.0, -5.0, None)


def test_composition_muscle_above_bodyweight():
    assert check_composition_consistency(75.0, None, 80.0)


def test_composition_no_bodyweight_no_check():
    assert check_composition_consistency(None, 20.0, 65.0) == []


def test_composition_only_fat_pct_ok():
    assert check_composition_consistency(76.8, 28.3, None) == []
