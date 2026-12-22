"""H3 (22.12.2026): Belastungssteuerung — ACWR + Volumen-Landmarks.

Pins:
- set_volume_load: Warmup -> 0, RIR-Faktoren (<=2: 1.0, <=4: 0.85, >4: 0.7),
  fehlendes RIR -> 1.0, Nicht-Strength -> 0.
- compute_acwr: Sweet-Spot 0.8-1.3, Spike > 1.5, insufficient_data bei
  < 4 Trainingstagen im 28-Tage-Fenster.
- weekly_primary_sets: nur primary, Warmups draussen.
- landmark_status_for: 10-20 in_range.
- detect_deload: nur bei steigender Last UND stagnierendem Trend.
- build_user_load_status: landmark_low_groups nur für Gruppen mit Historie.
- coaching: load_spike / deload_suggested / volume_landmark_low feuern
  nur mit status=ok.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import coaching as _coaching
from custom_components.ha_fitness import load as _load


def _row(day_offset, weight=100.0, reps=5, **kw):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    row = {
        "exercise_id": "bench_press",
        "weight": weight,
        "reps": reps,
        "metric_type": "strength",
        "created_at": (now - timedelta(days=day_offset)).isoformat(),
    }
    row.update(kw)
    return row


NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def test_set_volume_load_rir_factors():
    assert _load.set_volume_load(_row(1, rir=1)) == 500.0
    assert _load.set_volume_load(_row(1, rir=2)) == 500.0
    assert _load.set_volume_load(_row(1, rir=3)) == 425.0
    assert _load.set_volume_load(_row(1, rir=5)) == 350.0
    assert _load.set_volume_load(_row(1)) == 500.0  # no RIR -> full
    assert _load.set_volume_load(_row(1, set_type="warmup")) == 0.0
    assert _load.set_volume_load(_row(1, metric_type="cardio")) == 0.0
    assert _load.set_volume_load(_row(1, weight=0)) == 0.0


def test_acwr_sweet_spot():
    # Load uniformly spread over the chronic window (one day per week):
    # acute daily avg (500/7) == chronic daily avg (2000/28) -> ACWR 1.0.
    rows = [_row(d, weight=100.0) for d in (1, 8, 15, 22)]
    result = _load.compute_acwr(rows, now=NOW)
    assert result["status"] == "ok"
    assert result["acwr"] == 1.0
    assert result["zone"] == "sweet_spot"


def test_acwr_spike():
    # Heavy week (last 7 days) vs light chronic history.
    rows = [_row(d, weight=200.0) for d in (1, 2, 3, 4, 5)]
    rows += [_row(d, weight=50.0) for d in (10, 15, 20, 25)]
    result = _load.compute_acwr(rows, now=NOW)
    assert result["status"] == "ok"
    assert result["zone"] == "spike"
    assert result["acwr"] > 1.5


def test_acwr_insufficient_data():
    rows = [_row(1), _row(2)]  # only 2 training days
    result = _load.compute_acwr(rows, now=NOW)
    assert result["status"] == "insufficient_data"
    assert result["acwr"] is None
    assert result["zone"] is None


def test_weekly_primary_sets_only_primary():
    muscle_map = {
        "bench_press": [{"muscle_group_id": "chest", "role": "primary", "weight_factor": 1.0}],
        "row": [
            {"muscle_group_id": "back", "role": "primary", "weight_factor": 1.0},
            {"muscle_group_id": "biceps", "role": "secondary", "weight_factor": 0.5},
        ],
    }
    rows = [
        _row(1, exercise_id="bench_press"),
        _row(1, exercise_id="row"),
        _row(1, exercise_id="bench_press", set_type="warmup"),
        _row(10, exercise_id="bench_press"),  # outside 7-day window
    ]
    counts = _load.weekly_primary_sets(rows, muscle_map, now=NOW)
    assert counts == {"chest": 1, "back": 1}  # biceps secondary + warmup excluded


def test_landmark_status_for():
    assert _load.landmark_status_for(5) == "below"
    assert _load.landmark_status_for(10) == "in_range"
    assert _load.landmark_status_for(20) == "in_range"
    assert _load.landmark_status_for(21) == "above"


def test_detect_deload_requires_rising_load_and_stagnation():
    # Recent week heavy, previous week light.
    rows = [_row(d, weight=200.0) for d in (1, 2, 3, 4)]
    rows += [_row(d, weight=100.0) for d in (8, 9, 10, 11)]
    assert _load.detect_deload(rows, now=NOW, trend_pct_median=-1.5) is True
    # Rising load but improving trend -> no deload.
    assert _load.detect_deload(rows, now=NOW, trend_pct_median=2.0) is False
    # No trend data -> no deload (honest gating).
    assert _load.detect_deload(rows, now=NOW, trend_pct_median=None) is False
    # Flat load -> no deload even with stagnation.
    flat = [_row(d, weight=100.0) for d in (1, 2, 3, 4, 8, 9, 10, 11)]
    assert _load.detect_deload(flat, now=NOW, trend_pct_median=-1.0) is False


def test_build_user_load_status_landmark_low_only_with_history():
    muscle_map = {
        "bench_press": [{"muscle_group_id": "chest", "role": "primary", "weight_factor": 1.0}],
        "squat": [{"muscle_group_id": "quadriceps", "role": "primary", "weight_factor": 1.0}],
    }
    rows = [_row(d, exercise_id="bench_press") for d in (1, 2, 3, 4)]
    bundle = _load.build_user_load_status(
        rows, muscle_map, now=NOW, groups_with_history={"chest", "quadriceps"}
    )
    # chest: 4 primary sets this week -> below; quadriceps: 0 -> below.
    assert bundle["landmark_status"] == {"chest": "below", "quadriceps": "below"}
    assert set(bundle["landmark_low_groups"]) == {"chest", "quadriceps"}
    assert bundle["deload_suggested"] is False  # no trend data


def _coaching_kwargs(load_status):
    return {
        "level": 2,
        "pattern": {
            "weeks_span": 8.0,
            "distinct_days": 20,
            "total_sets": 200,
            "regularity_cv": 0.4,
        },
        "recent_sets": [],
        "goals": {},
        "load_status": load_status,
    }


def test_coaching_load_spike_fires():
    suggestions = _coaching.generate_coaching_suggestions(
        **_coaching_kwargs(
            {"status": "ok", "zone": "spike", "acwr": 2.1, "landmark_low_groups": []}
        )
    )
    assert any(s["id"] == "load_spike" for s in suggestions)


def test_coaching_load_suggestions_gated_on_status_ok():
    suggestions = _coaching.generate_coaching_suggestions(
        **_coaching_kwargs(
            {"status": "insufficient_data", "zone": "spike", "acwr": 2.1}
        )
    )
    assert not any(s["id"].startswith("load_") for s in suggestions)


def test_coaching_deload_and_landmark_suggestions():
    suggestions = _coaching.generate_coaching_suggestions(
        **_coaching_kwargs(
            {
                "status": "ok",
                "zone": "sweet_spot",
                "acwr": 1.0,
                "deload_suggested": True,
                "landmark_low_groups": ["biceps"],
            }
        )
    )
    assert any(s["id"] == "deload_suggested" for s in suggestions)
    assert any(s["id"] == "volume_landmark_low" for s in suggestions)
