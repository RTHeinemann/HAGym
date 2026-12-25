"""Tests for _replace_muscle_mappings (storage).

Covers the importer path: replacing mappings must remove stale rows that
are no longer in the source definition (the reason for the new service),
preserve weight factors verbatim (no sum==1.0 normalization), handle
empty lists (clear) and duplicate ids (last wins).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import storage as _storage_mod


@pytest.fixture()
def store(tmp_path):
    class _FakeConfig:
        def path(self, *parts):
            joined = os.path.join(str(tmp_path), *parts)
            os.makedirs(os.path.dirname(joined), exist_ok=True)
            return joined

    fake_hass = SimpleNamespace(config=_FakeConfig())
    store = _storage_mod.HAFitnessStore(fake_hass)
    store._initialize()
    yield store


def _rows(store, exercise_id):
    return store._get_muscle_groups_for_exercise(exercise_id)


def _by_group(rows):
    return {r["muscle_group_id"]: (r["role"], r["weight_factor"]) for r in rows}


def test_replace_removes_stale_mappings(store):
    store._assign_muscle_group_to_exercise("front_raise", "shoulders", "primary", 1.0)
    store._assign_muscle_group_to_exercise("front_raise", "chest", "secondary", 0.35)
    store._replace_muscle_mappings(
        "front_raise", [{"muscle_group_id": "shoulders", "role": "primary", "weight_factor": 1.0}]
    )
    assert _by_group(_rows(store, "front_raise")) == {"shoulders": ("primary", 1.0)}


def test_replace_preserves_weight_factors_verbatim(store):
    store._replace_muscle_mappings(
        "high_cable_fly",
        [
            {"muscle_group_id": "chest", "role": "primary", "weight_factor": 1.0},
            {"muscle_group_id": "shoulders", "role": "secondary", "weight_factor": 0.35},
            {"muscle_group_id": "rhomboids", "role": "secondary", "weight_factor": 0.3},
            {"muscle_group_id": "obliques", "role": "stabilizer", "weight_factor": 0.3},
        ],
    )
    assert _by_group(_rows(store, "high_cable_fly")) == {
        "chest": ("primary", 1.0),
        "shoulders": ("secondary", 0.35),
        "rhomboids": ("secondary", 0.3),
        "obliques": ("stabilizer", 0.3),
    }


def test_replace_empty_list_clears_mappings(store):
    store._assign_muscle_group_to_exercise("dips", "triceps", "primary", 1.0)
    store._replace_muscle_mappings("dips", [])
    assert _rows(store, "dips") == []


def test_replace_duplicate_ids_last_wins(store):
    store._replace_muscle_mappings(
        "row",
        [
            {"muscle_group_id": "lats", "role": "primary", "weight_factor": 1.0},
            {"muscle_group_id": "lats", "role": "secondary", "weight_factor": 0.5},
        ],
    )
    assert _by_group(_rows(store, "row")) == {"lats": ("secondary", 0.5)}


def test_replace_defaults_for_missing_role_and_factor(store):
    store._replace_muscle_mappings("plank", [{"muscle_group_id": "core"}])
    assert _by_group(_rows(store, "plank")) == {"core": ("primary", 1.0)}


def test_replace_skips_empty_group_ids(store):
    store._replace_muscle_mappings(
        "squat",
        [
            {"muscle_group_id": "  ", "role": "primary", "weight_factor": 1.0},
            {"muscle_group_id": "quads", "role": "primary", "weight_factor": 1.0},
        ],
    )
    assert _by_group(_rows(store, "squat")) == {"quads": ("primary", 1.0)}
