"""Tests for the M:N exercise<->equipment model (schema v13).

Covers:
- Migration v13: exercise_equipment table + backfill from legacy column
- Storage: link writes (add/update/replace), legacy column mirror, M:N filters,
  resolver policy (1 link -> id, several -> None, none -> legacy fallback)
- Coordinator: equipment_ids caching, exercise filtering per equipment,
  get_equipment_for_exercise resolution, save_set equipment resolution chain
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import coordinator as _coord_mod
from custom_components.ha_fitness import storage as _storage_mod
from custom_components.ha_fitness.const import METRIC_TYPE_STRENGTH


def _make_store(tmp_path: Path) -> _storage_mod.HAFitnessStore:
    hass = MagicMock()
    hass.config.path = MagicMock(return_value=str(tmp_path / "ha_fitness.db"))
    store = _storage_mod.HAFitnessStore(hass)
    store._initialize()
    return store


# ---------------------------------------------------------------------------
# migration v13
# ---------------------------------------------------------------------------

class TestMigrationV13:
    def test_fresh_db_has_link_table(self, tmp_path):
        store = _make_store(tmp_path)
        with store._connect() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='exercise_equipment'"
            ).fetchone()
            assert row is not None
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            assert version == 16

    def test_backfill_from_legacy_column(self, tmp_path):
        # Simulate a v12 database: exercises with legacy equipment_id, no links yet.
        db_path = tmp_path / "ha_fitness.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT);
            INSERT INTO schema_migrations(version, applied_at) VALUES (12, '2026-12-18T00:00:00+00:00');
            CREATE TABLE exercises (
                id TEXT PRIMARY KEY,
                name_en TEXT NOT NULL,
                name_de TEXT,
                muscle_group TEXT,
                equipment TEXT,
                equipment_id TEXT,
                metric_type TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );
            INSERT INTO exercises(id, name_en, name_de, equipment_id, created_at)
            VALUES('bicep_curl', 'Bicep Curl', 'Bizepscurls', 'szstange', '2026-12-18T00:00:00+00:00');
            INSERT INTO exercises(id, name_en, name_de, equipment_id, created_at)
            VALUES('shoulder_press', 'Shoulder Press', 'Schulterdrücken', 'langhantel', '2026-12-18T00:00:00+00:00');
            INSERT INTO exercises(id, name_en, name_de, equipment_id, created_at)
            VALUES('plank', 'Plank', 'Unterarmstütz', NULL, '2026-12-18T00:00:00+00:00');
            """
        )
        conn.commit()
        conn.close()

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _storage_mod.apply_migrations(conn)
        links = conn.execute(
            "SELECT exercise_id, equipment_id FROM exercise_equipment ORDER BY exercise_id"
        ).fetchall()
        assert [(r["exercise_id"], r["equipment_id"]) for r in links] == [
            ("bicep_curl", "szstange"),
            ("shoulder_press", "langhantel"),
        ]
        conn.close()


# ---------------------------------------------------------------------------
# storage level (real SQLite)
# ---------------------------------------------------------------------------

class TestExerciseEquipmentLinksStorage:
    def test_add_exercise_with_equipment_ids_writes_links_and_mirrors_column(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "bicep_curl", "Bicep Curl", "Bizepscurls", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False,
            ["szstange", "dumbbell_area", "cable_tower"],
        )
        links = store._get_all_exercise_equipment_links()
        assert links.get("bicep_curl") == ["szstange", "dumbbell_area", "cable_tower"]
        row = store._get_exercise("bicep_curl")
        assert row["equipment_id"] == "szstange"  # legacy mirror = first link
        assert row["equipment_ids"] == ["szstange", "dumbbell_area", "cable_tower"]

    def test_add_exercise_empty_equipment_ids_clears_links(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "bicep_curl", "Bicep Curl", "Bizepscurls", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, ["szstange"],
        )
        store._add_exercise(
            "bicep_curl", "Bicep Curl", "Bizepscurls", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, [],
        )
        assert store._get_all_exercise_equipment_links().get("bicep_curl", []) == []
        assert store._get_exercise("bicep_curl")["equipment_id"] is None

    def test_add_exercise_legacy_equipment_id_creates_single_link(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "face_pulls", "Face Pulls", "Face Pulls", None, None, "cable_tower",
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, None,
        )
        assert store._get_all_exercise_equipment_links().get("face_pulls") == ["cable_tower"]
        assert store._get_exercise("face_pulls")["equipment_id"] == "cable_tower"

    def test_set_links_dedupes_and_preserves_order(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "x", "X", "X", None, None, None, METRIC_TYPE_STRENGTH, True, 0
        )
        store._set_exercise_equipment_links("x", ["a", "b", "a", "c", "b"])
        assert store._get_all_exercise_equipment_links()["x"] == ["a", "b", "c"]
        store._set_exercise_equipment_links("x", ["c", "a"])
        assert store._get_all_exercise_equipment_links()["x"] == ["c", "a"]
        assert store._get_exercise("x")["equipment_id"] == "c"

    def test_get_exercises_attaches_equipment_ids(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "bicep_curl", "Bicep Curl", "Bizepscurls", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False,
            ["szstange", "cable_tower"],
        )
        rows = {str(r["id"]): r for r in store._get_exercises(enabled_only=False)}
        assert rows["bicep_curl"]["equipment_ids"] == ["szstange", "cable_tower"]

    def test_get_exercises_for_equipment_mn_filter(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "bicep_curl", "Bicep Curl", "Bizepscurls", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False,
            ["szstange", "cable_tower"],
        )
        store._add_exercise(
            "face_pulls", "Face Pulls", "Face Pulls", None, None, "cable_tower",
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, None,
        )
        sz = [str(r["id"]) for r in store._get_exercises_for_equipment("szstange", False)]
        cable = [str(r["id"]) for r in store._get_exercises_for_equipment("cable_tower", False)]
        none_eq = [str(r["id"]) for r in store._get_exercises_for_equipment(None, False)]
        # M:N: bicep_curl ist mit BEIDEN verknüpft -> in beiden Filtern sichtbar.
        assert "bicep_curl" in sz
        assert "bicep_curl" in cable
        # Legacy-Spalten-Seed (DEFAULT_EXERCISE_EQUIPMENT_MAP) trifft den OR-Zweig.
        assert "face_pulls" in cable
        assert len(none_eq) >= 2  # no equipment filter -> everything enabled

    def test_resolve_equipment_policy(self, tmp_path):
        store = _make_store(tmp_path)
        store._add_exercise(
            "single", "Single", "Single", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, ["only_one"],
        )
        store._add_exercise(
            "multi", "Multi", "Multi", None, None, None,
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, ["a", "b"],
        )
        store._add_exercise(
            "legacy", "Legacy", "Legacy", None, None, "legacy_eq",
            METRIC_TYPE_STRENGTH, True, 0, False, 1.0, False, None,
        )
        with store._connect() as conn:
            assert store._resolve_equipment_for_exercise(conn, "single") == "only_one"
            assert store._resolve_equipment_for_exercise(conn, "multi") is None  # ambiguous -> never guess
            assert store._resolve_equipment_for_exercise(conn, "legacy") == "legacy_eq"
            assert store._resolve_equipment_for_exercise(conn, "missing") is None


# ---------------------------------------------------------------------------
# coordinator level
# ---------------------------------------------------------------------------

def _mn_coordinator() -> _coord_mod.HAFitnessCoordinator:
    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord._exercise_by_id = {}
    coord._exercises = []
    coord._equipment = []
    coord._equipment_by_id = {}
    coord._equipment_runtime_state = {}
    coord._active_equipment_id = None
    coord._active_exercise_id = None
    coord._exercise_options = []
    coord._exercise_display_to_id = {}
    coord._workout_state = _coord_mod.STATE_ACTIVE
    coord._locale = "de"
    coord._doppel_zaehlen = False
    coord.hass = MagicMock()
    coord._store = MagicMock()
    coord._notify_listeners = MagicMock()
    coord.async_refresh_statistics = AsyncMock()
    coord.resolve_user_id = AsyncMock(return_value="u1")
    return coord


def _add_cached_exercise(coord, exercise_id: str, equipment_ids: list[str], legacy: str | None = None) -> None:
    row = {
        "id": exercise_id,
        "name_en": exercise_id.title(),
        "name_de": exercise_id.title(),
        "metric_type": METRIC_TYPE_STRENGTH,
        "doppel_zaehlen": 0,
        "enabled": 1,
        "sort_order": 0,
        "equipment_ids": equipment_ids,
        "equipment_id": legacy,
    }
    coord._exercises.append(row)
    coord._exercise_by_id[exercise_id] = row


class TestCoordinatorEquipmentResolution:
    def test_exercise_equipment_ids(self):
        coord = _mn_coordinator()
        _add_cached_exercise(coord, "bicep_curl", ["szstange", "cable_tower"], legacy="szstange")
        assert coord.exercise_equipment_ids("bicep_curl") == ["szstange", "cable_tower"]
        assert coord.exercise_equipment_ids("missing") == []
        assert coord.exercise_equipment_ids(None) == []

    def test_get_equipment_for_exercise_policy(self):
        coord = _mn_coordinator()
        _add_cached_exercise(coord, "single", ["only_one"], legacy="only_one")
        _add_cached_exercise(coord, "multi", ["a", "b"], legacy="a")
        _add_cached_exercise(coord, "legacy", [], legacy="legacy_eq")
        _add_cached_exercise(coord, "none", [], legacy=None)
        assert coord.get_equipment_for_exercise("single") == "only_one"
        assert coord.get_equipment_for_exercise("multi") is None  # ambiguous
        assert coord.get_equipment_for_exercise("legacy") == "legacy_eq"  # legacy fallback
        assert coord.get_equipment_for_exercise("none") is None
        assert coord.get_equipment_for_exercise("missing") is None

    def test_get_exercises_for_equipment_mn(self):
        coord = _mn_coordinator()
        _add_cached_exercise(coord, "bicep_curl", ["szstange", "cable_tower"], legacy="szstange")
        _add_cached_exercise(coord, "face_pulls", [], legacy="cable_tower")
        sz = [str(r["id"]) for r in coord.get_exercises_for_equipment("szstange")]
        cable = [str(r["id"]) for r in coord.get_exercises_for_equipment("cable_tower")]
        assert sz == ["bicep_curl"]
        assert cable == ["bicep_curl", "face_pulls"]  # M:N link wins over legacy column
        assert len(coord.get_exercises_for_equipment(None)) == 2

    def test_rebuild_exercise_options_filters_by_active_equipment(self):
        coord = _mn_coordinator()
        _add_cached_exercise(coord, "bicep_curl", ["szstange"], legacy="szstange")
        _add_cached_exercise(coord, "face_pulls", ["cable_tower"], legacy="cable_tower")
        _add_cached_exercise(coord, "plank", [], legacy=None)

        coord._active_equipment_id = "szstange"
        coord._rebuild_exercise_options()
        assert coord._exercise_display_to_id == {"Bicep Curl": "bicep_curl"} or list(coord._exercise_display_to_id.values()) == ["bicep_curl"]

        coord._active_equipment_id = "cable_tower"
        coord._rebuild_exercise_options()
        assert list(coord._exercise_display_to_id.values()) == ["face_pulls"]

        coord._active_equipment_id = None
        coord._rebuild_exercise_options()
        assert set(coord._exercise_display_to_id.values()) == {"bicep_curl", "face_pulls", "plank"}


class TestPersistSetEquipmentResolution:
    def _persist_coord(self):
        coord = _mn_coordinator()
        saved: list[dict] = []

        async def save_set(**kwargs):
            saved.append(kwargs)
            return 7

        coord._store.async_save_set = AsyncMock(side_effect=save_set)
        return coord, saved

    @pytest.mark.asyncio
    async def test_explicit_equipment_wins(self):
        coord, saved = self._persist_coord()
        _add_cached_exercise(coord, "bicep_curl", ["szstange", "cable_tower"], legacy="szstange")
        await coord._persist_set(
            user_id="u1", workout_id=1, set_number=1, exercise_id="bicep_curl",
            exercise_display="Bizepscurls", weight=40, reps=8, notes=None,
            selected_equipment_id="cable_tower",
        )
        assert saved[-1]["equipment_id"] == "cable_tower"

    @pytest.mark.asyncio
    async def test_active_equipment_used_when_no_explicit(self):
        coord, saved = self._persist_coord()
        _add_cached_exercise(coord, "bicep_curl", ["szstange", "cable_tower"], legacy="szstange")
        coord._active_equipment_id = "szstange"
        await coord._persist_set(
            user_id="u1", workout_id=1, set_number=1, exercise_id="bicep_curl",
            exercise_display="Bizepscurls", weight=40, reps=8, notes=None,
            selected_equipment_id=None,
        )
        assert saved[-1]["equipment_id"] == "szstange"

    @pytest.mark.asyncio
    async def test_single_link_fallback(self):
        coord, saved = self._persist_coord()
        _add_cached_exercise(coord, "face_pulls", ["cable_tower"], legacy="cable_tower")
        coord._active_equipment_id = None
        await coord._persist_set(
            user_id="u1", workout_id=1, set_number=1, exercise_id="face_pulls",
            exercise_display="Face Pulls", weight=20, reps=12, notes=None,
            selected_equipment_id=None,
        )
        assert saved[-1]["equipment_id"] == "cable_tower"

    @pytest.mark.asyncio
    async def test_ambiguous_multi_link_without_selection_logs_without_equipment(self):
        coord, saved = self._persist_coord()
        _add_cached_exercise(coord, "bicep_curl", ["szstange", "cable_tower"], legacy="szstange")
        coord._active_equipment_id = None
        await coord._persist_set(
            user_id="u1", workout_id=1, set_number=1, exercise_id="bicep_curl",
            exercise_display="Bizepscurls", weight=40, reps=8, notes=None,
            selected_equipment_id=None,
        )
        assert saved[-1]["equipment_id"] is None  # never guess