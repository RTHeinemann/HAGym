"""H8 (22.12.2026): Datenqualitaet — Ranges, Duplikate, Backdating-Regel.

Pins:
- validate_set_range: 0..500 kg, 1..50 Wdh; None wird uebersprungen
  (update_set); Nicht-Zahlen -> Fehler.
- is_duplicate_set: gleiche Uebung/Gewicht/Wdh. innerhalb 60 s ->
  True; aelter, anderes Gewicht oder andere Uebung -> False.
- Backdating nur ueber update_set (save_set hat keinen created_at).
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness.validation import (
    is_duplicate_set,
    validate_set_range,
)

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def test_validate_set_range_ok():
    assert validate_set_range(100.0, 5) == []
    assert validate_set_range(0.0, 1) == []  # reines Koerpergewicht
    assert validate_set_range(500.0, 50) == []  # Grenzen sind erlaubt


def test_validate_set_range_upper_bounds():
    assert any("500" in e for e in validate_set_range(501.0, 5))
    assert any("50" in e for e in validate_set_range(100.0, 51))


def test_validate_set_range_lower_bounds():
    assert validate_set_range(-1.0, 5)
    assert validate_set_range(100.0, 0)


def test_validate_set_range_none_skipped():
    assert validate_set_range(None, None) == []
    assert validate_set_range(None, 5) == []
    assert validate_set_range(100.0, None) == []


def test_validate_set_range_non_numeric():
    assert validate_set_range("abc", 5)
    assert validate_set_range(100.0, "x")


def _latest(exercise="bench_press", weight=100.0, reps=5, seconds_ago=30):
    return {
        "exercise_id": exercise,
        "weight": weight,
        "reps": reps,
        "created_at": (NOW - timedelta(seconds=seconds_ago)).isoformat(),
    }


def test_duplicate_within_60s():
    assert is_duplicate_set(_latest(), "bench_press", 100.0, 5, now=NOW) is True


def test_duplicate_boundary_60s():
    assert is_duplicate_set(_latest(seconds_ago=60), "bench_press", 100.0, 5, now=NOW) is True
    assert is_duplicate_set(_latest(seconds_ago=61), "bench_press", 100.0, 5, now=NOW) is False


def test_not_duplicate_different_weight_or_reps():
    assert is_duplicate_set(_latest(), "bench_press", 102.5, 5, now=NOW) is False
    assert is_duplicate_set(_latest(), "bench_press", 100.0, 6, now=NOW) is False


def test_not_duplicate_different_exercise():
    assert is_duplicate_set(_latest(), "squat", 100.0, 5, now=NOW) is False


def test_not_duplicate_no_row():
    assert is_duplicate_set(None, "bench_press", 100.0, 5, now=NOW) is False


def test_duplicate_bad_created_at():
    row = _latest()
    row["created_at"] = "nicht-ein-datum"
    assert is_duplicate_set(row, "bench_press", 100.0, 5, now=NOW) is False
