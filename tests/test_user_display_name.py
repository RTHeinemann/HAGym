"""Tests for per-user display names (set_user_display_name service path).

Covers:
- Storage _upsert_user sets/overwrites display_name; empty input preserves existing
- Coordinator.async_set_user_display_name persists + updates cached user rows
- list_persons resolution: DB display_name shows for lanes without an HA user
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import coordinator as _coord_mod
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


class TestUpsertUserDisplayName:
    def test_set_and_overwrite(self, store):
        store._upsert_user("u1", "Lucas", None)
        store._upsert_user("u1", "Lucas M.", None)
        row = store._get_user("u1")
        assert row["display_name"] == "Lucas M."

    def test_empty_preserves_existing(self, store):
        store._upsert_user("u1", "Lucas", None)
        store._upsert_user("u1", "", None)
        row = store._get_user("u1")
        assert row["display_name"] == "Lucas"

    def test_null_preserves_existing(self, store):
        store._upsert_user("u1", "Lucas", None)
        store._upsert_user("u1", None, None)
        row = store._get_user("u1")
        assert row["display_name"] == "Lucas"


class TestCoordinatorDisplayName:
    def _coord(self) -> "_coord_mod.HAFitnessCoordinator":
        coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
        coord._store = MagicMock()
        coord._store.async_upsert_user = AsyncMock()
        coord._users = [{"id": "u1", "display_name": None}]
        coord._notify_listeners = MagicMock()
        return coord

    @pytest.mark.asyncio
    async def test_persists_and_updates_cache(self):
        coord = self._coord()
        await coord.async_set_user_display_name("u1", "Lucas")
        coord._store.async_upsert_user.assert_awaited_once_with("u1", "Lucas", None)
        assert coord._users[0]["display_name"] == "Lucas"
        coord._notify_listeners.assert_called_once()

    @pytest.mark.asyncio
    async def test_unknown_lane_still_persists(self):
        coord = self._coord()
        await coord.async_set_user_display_name("u9", "Fremd")
        coord._store.async_upsert_user.assert_awaited_once_with("u9", "Fremd", None)
        assert coord._users[0]["display_name"] is None

    def test_user_display_name_db_row_wins(self):
        coord = self._coord()
        coord._users = [{"id": "u1", "display_name": "Lucas"}]
        assert coord.user_display_name("u1") == "Lucas"

    def test_user_display_name_falls_back_to_id(self):
        coord = self._coord()
        assert coord.user_display_name("nobody") == "nobody"

    def test_user_display_name_ha_user_fallback(self):
        coord = self._coord()
        coord._users = [{"id": "other", "display_name": "X"}]
        coord.hass = SimpleNamespace(
            auth=SimpleNamespace(
                async_get_users=lambda: [SimpleNamespace(id="u1", name="Lucas", username=None)]
            )
        )
        assert coord.user_display_name("u1") == "Lucas"

    @pytest.mark.asyncio
    async def test_resolve_user_id_preserves_manual_name_unbound(self):
        # resolve_user_id darf einen manuell gesetzten display_name
        # für unbound Lanes NICHT auf die Roh-ID downgraden.
        coord = self._coord()
        coord._get_ha_user = MagicMock(return_value=None)
        coord._resolve_personal_user_id = MagicMock(return_value="u1")
        coord._current_user_id = None
        coord._selected_user_id = None
        coord.hass = SimpleNamespace(
            auth=SimpleNamespace(async_get_users=lambda: [])
        )
        await coord.resolve_user_id(None)
        coord._store.async_upsert_user.assert_awaited_once_with("u1", None, None)

    @pytest.mark.asyncio
    async def test_resolve_user_id_uses_ha_name_for_bound_lane(self):
        coord = self._coord()
        coord._get_ha_user = MagicMock(
            return_value=SimpleNamespace(name="Lucas", username=None)
        )
        coord._resolve_personal_user_id = MagicMock(return_value="u1")
        coord._current_user_id = None
        coord._selected_user_id = None
        coord.hass = SimpleNamespace(
            auth=SimpleNamespace(async_get_users=lambda: [])
        )
        await coord.resolve_user_id(None)
        coord._store.async_upsert_user.assert_awaited_once_with("u1", "Lucas", None)