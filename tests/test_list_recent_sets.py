"""Tests for list_recent_sets — the id source for update_set/delete_set.

Covers:
- Storage read path: _get_recent_sets ordering (created_at DESC, id DESC),
  user-lane filter, limit
- The REGISTERED service schema (the real validation — rpe-400 lesson:
  services.yaml is only UI documentation)
- Handler: merges coordinator rows newest-first, clamps limit to 1..200,
  treats empty user_id as "no filter", raises when no coordinator exists
"""

from __future__ import annotations

import importlib
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.ha_fitness import const as _const_mod
from custom_components.ha_fitness import storage as _storage_mod

# "from ... import __init__" greift das Attribut, nicht das Modul —
# importlib holt zuverlässig das Paket-Modul selbst.
_pkg_mod = importlib.import_module("custom_components.ha_fitness")


@pytest.fixture()
def store(tmp_path):
    """Provide a HAFitnessStore backed by a temp file DB (no HA runtime)."""

    class _FakeConfig:
        def path(self, *parts):
            joined = os.path.join(str(tmp_path), *parts)
            os.makedirs(os.path.dirname(joined), exist_ok=True)
            return joined

    fake_hass = SimpleNamespace(config=_FakeConfig())
    store = _storage_mod.HAFitnessStore(fake_hass)
    store._initialize()
    yield store


def _dt(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, 0, 0, tzinfo=timezone.utc)


def _save(store, *, user_id="u1", exercise="bench_press", weight=100.0,
          reps=5, day=1, hour=12):
    return store._save_set(
        user_id, None, exercise, exercise, None,
        weight, reps, weight * reps, None, _dt(day, hour),
    )


class TestStorageReadPath:
    def test_rows_carry_ids_and_sort_newest_first(self, store):
        _save(store, user_id="u1", day=1)
        _save(store, user_id="u1", day=3)
        _save(store, user_id="u1", day=2)
        rows = store._get_recent_sets(10, None)
        assert len(rows) == 3
        assert all("id" in r for r in rows)
        days = [r["created_at"] for r in rows]
        # created_at ist UTC-ISO — lexikalisch sortierbar (Storage-Konvention)
        assert days == sorted(days, reverse=True)

    def test_user_filter_isolates_lanes(self, store):
        _save(store, user_id="u1", day=1)
        _save(store, user_id="u2", day=2)
        rows = store._get_recent_sets(10, "u1")
        assert len(rows) == 1
        assert rows[0]["user_id"] == "u1"

    def test_limit_caps_rows(self, store):
        for day in range(1, 6):
            _save(store, user_id="u1", day=day)
        rows = store._get_recent_sets(2, None)
        assert len(rows) == 2


class TestServiceSchema:
    """The registered schema is the REAL validation (rpe-400 lesson)."""

    @staticmethod
    def _captured():
        registered: dict = {}

        class _FakeServices:
            def has_service(self, domain, name):
                return False

            def async_register(self, domain, name, handler, schema=None, **kwargs):
                registered[name] = (handler, schema)

        fake_hass = SimpleNamespace(services=_FakeServices(), data={})
        _pkg_mod._register_services(fake_hass)
        return registered

    def test_service_is_registered(self):
        assert "list_recent_sets" in self._captured()

    def test_schema_accepts_empty_and_coerces_limit(self):
        _handler, schema = self._captured()["list_recent_sets"]
        assert schema is not None
        assert schema({}) == {}
        result = schema({"limit": "5", "user_id": "u1"})
        assert result["limit"] == 5
        assert isinstance(result["limit"], int)
        assert result["user_id"] == "u1"

    def test_schema_rejects_non_numeric_limit(self):
        _handler, schema = self._captured()["list_recent_sets"]
        with pytest.raises(Exception) as excinfo:
            schema({"limit": "viel"})
        assert type(excinfo.value).__name__ in ("MultipleInvalid", "Invalid")


class TestHandler:
    """Handler behaviour with fake coordinators (no HA runtime)."""

    @staticmethod
    def _run(call_data, coordinators):
        registered: dict = {}

        class _FakeServices:
            def has_service(self, domain, name):
                return False

            def async_register(self, domain, name, handler, schema=None, **kwargs):
                registered[name] = (handler, schema)

        fake_hass = SimpleNamespace(
            services=_FakeServices(),
            data={_const_mod.DOMAIN: dict(enumerate(coordinators))}
            if coordinators else {},
        )
        _pkg_mod._register_services(fake_hass)
        handler = registered["list_recent_sets"][0]
        return handler, registered

    def test_handler_returns_count_and_sets(self):
        coord = SimpleNamespace(
            async_list_recent_sets=AsyncMock(
                return_value=[
                    {"id": 2, "created_at": "2026-12-02T12:00:00+00:00"},
                    {"id": 1, "created_at": "2026-12-01T12:00:00+00:00"},
                ]
            )
        )
        handler, _ = self._run({}, [coord])
        import asyncio

        result = asyncio.run(handler(SimpleNamespace(data={})))
        assert result["count"] == 2
        assert [r["id"] for r in result["sets"]] == [2, 1]

    def test_handler_clamps_limit_and_normalises_user(self):
        coord = SimpleNamespace(async_list_recent_sets=AsyncMock(return_value=[]))
        handler, _ = self._run({"limit": 0, "user_id": "  "}, [coord])
        import asyncio

        asyncio.run(handler(SimpleNamespace(data={"limit": 0, "user_id": "  "})))
        # Limit 0 → Clamp auf 1, user_id "" → None (kein Filter)
        coord.async_list_recent_sets.assert_awaited_once_with(1, None)

    def test_handler_clamps_limit_upper_bound(self):
        coord = SimpleNamespace(async_list_recent_sets=AsyncMock(return_value=[]))
        handler, _ = self._run({"limit": 9999}, [coord])
        import asyncio

        asyncio.run(handler(SimpleNamespace(data={"limit": 9999})))
        coord.async_list_recent_sets.assert_awaited_once_with(200, None)

    def test_handler_raises_without_coordinators(self):
        handler, _ = self._run({}, [])
        import asyncio
        from homeassistant.exceptions import HomeAssistantError

        with pytest.raises(HomeAssistantError):
            asyncio.run(handler(SimpleNamespace(data={})))
