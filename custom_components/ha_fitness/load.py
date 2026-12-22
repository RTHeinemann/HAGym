"""Load-management (H3, 22.12.2026): ACWR + muscle-group volume landmarks.

Pure functions only — no Home Assistant imports — so every rule here is
trivially unit-testable and reusable (sensors, coaching).

Design rules:
* Volume load = weight x reps x RIR-proximity factor (H2 set-quality).
  Warmup sets contribute 0 (they are excluded from volume at write time
  and double-guarded here). Missing RIR -> factor 1.0 (no guessing).
* ACWR = acute (7-day) daily-average load / chronic (28-day) daily-average
  load (Gabbett sweet spot 0.8-1.3). Needs >= 4 training days inside the
  chronic window, else "insufficient_data" — never a guessed ratio.
* Volume landmarks per Schoenfeld meta-analysis: 10-20 primary sets per
  muscle group per week. Only groups with training history are judged
  (no nagging about groups the user never trains).
* Deload suggestion requires BOTH a rising load trend (>= 10 % over the
  previous week) AND a stagnating strength trend (median trend_pct <= 0).
  Load alone never triggers a deload recommendation.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

DEFAULT_ACUTE_DAYS = 7
DEFAULT_CHRONIC_DAYS = 28
MIN_CHRONIC_DAYS_WITH_DATA = 4
LANDMARK_LOW_SETS = 10
LANDMARK_HIGH_SETS = 20
DELOAD_LOAD_RISE_PCT = 10.0

ZONE_UNDERLOAD = "underload"
ZONE_BUILDING = "building"
ZONE_SWEET_SPOT = "sweet_spot"
ZONE_ELEVATED = "elevated"
ZONE_SPIKE = "spike"


def _parse_dt(value: object) -> Optional[datetime]:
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


def _to_float(value: object) -> Optional[float]:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number


def rir_factor(rir: object) -> float:
    """Proximity-to-failure factor for volume load.

    RIR <= 2 (near failure) counts fully; mid-range sets slightly less;
    far-from-failure sets (RIR > 4) least. Missing/invalid RIR -> 1.0
    (historical rows have no RIR; do not discount them retroactively).
    """
    value = _to_float(rir)
    if value is None:
        return 1.0
    if value <= 2.0:
        return 1.0
    if value <= 4.0:
        return 0.85
    return 0.7


def set_volume_load(row: dict[str, Any]) -> float:
    """Volume load of one set row; 0.0 for warmups / non-strength / invalid."""
    if str(row.get("set_type") or "").strip().lower() == "warmup":
        return 0.0
    if str(row.get("metric_type") or "strength").lower() != "strength":
        return 0.0
    weight = _to_float(row.get("weight"))
    reps = _to_float(row.get("reps"))
    if weight is None or reps is None or weight <= 0 or reps <= 0:
        return 0.0
    return weight * reps * rir_factor(row.get("rir"))


def daily_loads(
    rows: list[dict[str, Any]],
    now: Optional[datetime] = None,
    window_days: int = DEFAULT_CHRONIC_DAYS,
) -> dict[str, float]:
    """Aggregate volume load per calendar day (UTC) within the window."""
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    by_day: dict[str, float] = {}
    for row in rows or []:
        dt = _parse_dt(row.get("created_at"))
        if dt is None or dt < cutoff:
            continue
        load = set_volume_load(row)
        if load <= 0:
            continue
        key = dt.date().isoformat()
        by_day[key] = by_day.get(key, 0.0) + load
    return by_day


def _zone_for(acwr: float) -> str:
    if acwr < 0.5:
        return ZONE_UNDERLOAD
    if acwr < 0.8:
        return ZONE_BUILDING
    if acwr <= 1.3:
        return ZONE_SWEET_SPOT
    if acwr <= 1.5:
        return ZONE_ELEVATED
    return ZONE_SPIKE


def compute_acwr(
    rows: list[dict[str, Any]],
    now: Optional[datetime] = None,
    acute_days: int = DEFAULT_ACUTE_DAYS,
    chronic_days: int = DEFAULT_CHRONIC_DAYS,
) -> dict[str, Any]:
    """Acute:chronic workload ratio over daily-average volume loads.

    ``acute_avg``/``chronic_avg`` are per-calendar-day averages inside
    their windows (days without training count as 0 in the denominator —
    the standard EWMA-free definition, honest about rest days).
    """
    if now is None:
        now = datetime.now(timezone.utc)
    acute = daily_loads(rows, now=now, window_days=acute_days)
    chronic = daily_loads(rows, now=now, window_days=chronic_days)
    acute_total = sum(acute.values())
    chronic_total = sum(chronic.values())
    acute_avg = acute_total / max(acute_days, 1)
    chronic_avg = chronic_total / max(chronic_days, 1)
    result: dict[str, Any] = {
        "status": "insufficient_data",
        "acute_total": round(acute_total, 1),
        "chronic_total": round(chronic_total, 1),
        "acute_avg": round(acute_avg, 1),
        "chronic_avg": round(chronic_avg, 1),
        "days_with_data": len(chronic),
        "days_with_data_acute": len(acute),
        "acute_days": acute_days,
        "chronic_days": chronic_days,
        "acwr": None,
        "zone": None,
    }
    if len(chronic) < MIN_CHRONIC_DAYS_WITH_DATA or chronic_avg <= 0:
        return result
    acwr = acute_avg / chronic_avg
    result.update(
        {
            "status": "ok",
            "acwr": round(acwr, 2),
            "zone": _zone_for(acwr),
        }
    )
    return result


def weekly_primary_sets(
    rows: list[dict[str, Any]],
    muscle_map: dict[str, list[dict[str, Any]]],
    now: Optional[datetime] = None,
    window_days: int = DEFAULT_ACUTE_DAYS,
) -> dict[str, int]:
    """Count PRIMARY sets per muscle group inside the trailing window.

    Warmups and non-strength rows are excluded; only mappings with
    role == "primary" count (secondary/stabilizer work does not drive
    the landmark). Groups without primary sets are absent.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    counts: dict[str, int] = {}
    for row in rows or []:
        if str(row.get("set_type") or "").strip().lower() == "warmup":
            continue
        if str(row.get("metric_type") or "strength").lower() != "strength":
            continue
        dt = _parse_dt(row.get("created_at"))
        if dt is None or dt < cutoff:
            continue
        for mapping in muscle_map.get(str(row.get("exercise_id") or ""), []):
            if str(mapping.get("role") or "").strip().lower() != "primary":
                continue
            mg_id = str(mapping.get("muscle_group_id") or "").strip()
            if mg_id:
                counts[mg_id] = counts.get(mg_id, 0) + 1
    return counts


def landmark_status_for(primary_sets: int) -> str:
    """Schoenfeld landmark band for weekly primary sets (10-20/week)."""
    if primary_sets < LANDMARK_LOW_SETS:
        return "below"
    if primary_sets > LANDMARK_HIGH_SETS:
        return "above"
    return "in_range"


def detect_deload(
    rows: list[dict[str, Any]],
    now: Optional[datetime] = None,
    trend_pct_median: Optional[float] = None,
) -> bool:
    """Deload hint: rising load AND stagnating strength trend.

    Both conditions are required: load rising >= DELOAD_LOAD_RISE_PCT over
    the previous week and a median strength trend <= 0. Without trend
    data no deload is suggested (honest gating).
    """
    if trend_pct_median is None or trend_pct_median > 0:
        return False
    if now is None:
        now = datetime.now(timezone.utc)
    # Calendar-day split of the last 14 days: recent = strictly after the
    # 7-day boundary date, previous = on/before it (no window overlap).
    last_14 = daily_loads(rows, now=now, window_days=14)
    boundary = (now - timedelta(days=7)).date().isoformat()
    recent = {k: v for k, v in last_14.items() if k > boundary}
    previous = {k: v for k, v in last_14.items() if k <= boundary}
    recent_avg = sum(recent.values()) / 7.0
    previous_avg = sum(previous.values()) / 7.0
    if previous_avg <= 0 or len(previous) < 2:
        return False
    return (recent_avg - previous_avg) / previous_avg * 100.0 >= DELOAD_LOAD_RISE_PCT


def build_user_load_status(
    user_sets: list[dict[str, Any]],
    muscle_map: dict[str, list[dict[str, Any]]],
    now: Optional[datetime] = None,
    groups_with_history: Optional[set[str]] = None,
    trend_pct_median: Optional[float] = None,
) -> dict[str, Any]:
    """Full load bundle for one user lane (sensor + coaching input)."""
    if now is None:
        now = datetime.now(timezone.utc)
    acwr = compute_acwr(user_sets, now=now)
    weekly = weekly_primary_sets(user_sets, muscle_map, now=now)
    history = set(groups_with_history or weekly.keys())
    landmark_status = {
        group_id: landmark_status_for(weekly.get(group_id, 0))
        for group_id in sorted(history)
    }
    landmark_low = [
        group_id
        for group_id, status in landmark_status.items()
        if status == "below"
    ]
    deload = detect_deload(user_sets, now=now, trend_pct_median=trend_pct_median)
    return {
        "status": acwr["status"],
        "acwr": acwr["acwr"],
        "zone": acwr["zone"],
        "acute_avg": acwr["acute_avg"],
        "chronic_avg": acwr["chronic_avg"],
        "acute_total": acwr["acute_total"],
        "chronic_total": acwr["chronic_total"],
        "days_with_data": acwr["days_with_data"],
        "weekly_primary_sets": weekly,
        "landmark_status": landmark_status,
        "landmark_low_groups": landmark_low,
        "deload_suggested": deload,
        "acute_days": DEFAULT_ACUTE_DAYS,
        "chronic_days": DEFAULT_CHRONIC_DAYS,
    }

