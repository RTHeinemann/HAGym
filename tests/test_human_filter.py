"""Tests for the human filter: only HA-person-backed users get HAGym lanes.

Covers:
- Coordinator._human_signals reads person states (user_id attr + friendly_name)
- list_persons marks every row with "human" (person link OR name match)
- Users without a person are NOT human (MQTT-User, HA Cast, Supervisor, ...)
- Fail-open when there are no person states at all
- Legacy/unbound HAGym rows get the human flag too
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from custom_components.ha_fitness import coordinator as _coord_mod


def _person_state(name: str | None = None, user_id: str | None = None):
    attrs: dict = {}
    if name is not None:
        attrs["friendly_name"] = name
    if user_id is not None:
        attrs["user_id"] = user_id
    return SimpleNamespace(attributes=attrs)


def _make_coordinator(ha_users, person_states, hagym_rows=None):
    hass = MagicMock()
    hass.data = {"ha_fitness": {"entry-1": None}}
    auth_users = [
        SimpleNamespace(
            id=u["id"],
            name=u.get("name"),
            username=u.get("username"),
            is_owner=u.get("is_owner", False),
            is_local=u.get("is_local", True),
        )
        for u in ha_users
    ]
    hass.auth.async_get_users = lambda: auth_users
    hass.states.async_all = lambda domain: person_states if domain == "person" else []

    coord = _coord_mod.HAFitnessCoordinator.__new__(_coord_mod.HAFitnessCoordinator)
    coord.hass = hass
    coord._store = MagicMock()
    coord._store.async_get_set_count = AsyncMock(return_value=0)
    coord._store.async_get_workout_count = AsyncMock(return_value=0)
    coord._current_user_id = None
    coord._selected_user_id = None
    coord._current_workout_user_id = None
    coord._last_saved_set = None
    coord._users = hagym_rows or []
    return coord


def _rows_by_id(coord):
    import asyncio

    return {row["id"]: row for row in asyncio.run(coord.list_persons())}


class TestHumanFilter:
    def test_person_link_marks_human(self):
        """Person with matching user_id attribute -> human (Lucas/Jarvis case)."""
        coord = _make_coordinator(
            ha_users=[{"id": "u1", "name": "Lucas Mueller", "username": "lucas"}],
            person_states=[_person_state(name="Lucas Mueller", user_id="u1")],
        )
        rows = _rows_by_id(coord)
        assert rows["u1"]["human"] is True

    def test_person_name_match_without_link_marks_human(self):
        """Person without user_id link but matching name -> human (Felicitas case)."""
        coord = _make_coordinator(
            ha_users=[{"id": "u2", "name": "Felicitas", "username": "felicitas"}],
            person_states=[_person_state(name="Felicitas")],  # no user_id attr
        )
        rows = _rows_by_id(coord)
        assert rows["u2"]["human"] is True

    def test_user_without_person_is_not_human(self):
        """MQTT-User / HA Cast / Supervisor style users -> not human."""
        coord = _make_coordinator(
            ha_users=[
                {"id": "u1", "name": "Lucas Mueller", "username": "lucas"},
                {"id": "u-mqtt", "name": "MQTT-User", "username": "mqtt-user"},
            ],
            person_states=[_person_state(name="Lucas Mueller", user_id="u1")],
        )
        rows = _rows_by_id(coord)
        assert rows["u1"]["human"] is True
        assert rows["u-mqtt"]["human"] is False

    def test_fail_open_without_person_states(self):
        """No person states at all -> filter fails open (all human)."""
        coord = _make_coordinator(
            ha_users=[{"id": "u1", "name": "Lucas", "username": "lucas"}],
            person_states=[],
        )
        rows = _rows_by_id(coord)
        assert rows["u1"]["human"] is True

    def test_legacy_unbound_row_gets_flag(self):
        """Legacy HAGym row without HA user/person -> human False (no entities)."""
        coord = _make_coordinator(
            ha_users=[{"id": "u1", "name": "Lucas Mueller", "username": "lucas"}],
            person_states=[_person_state(name="Lucas Mueller", user_id="u1")],
            hagym_rows=[{"id": "u1", "display_name": "Lucas Mueller", "ha_username": "lucas"},
                        {"id": "legacy-1", "display_name": "legacy", "ha_username": None}],
        )
        rows = _rows_by_id(coord)
        assert rows["u1"]["human"] is True
        assert rows["legacy-1"]["human"] is False

    def test_name_match_case_insensitive_and_trimmed(self):
        coord = _make_coordinator(
            ha_users=[{"id": "u2", "name": "Felicitas", "username": "felicitas"}],
            person_states=[_person_state(name="  FELICITAS  ")],
        )
        rows = _rows_by_id(coord)
        assert rows["u2"]["human"] is True

    def test_person_states_error_fails_open(self):
        """hass.states.async_all raising -> fail open (all human)."""
        coord = _make_coordinator(
            ha_users=[{"id": "u1", "name": "Lucas", "username": "lucas"}],
            person_states=[],
        )
        coord.hass.states.async_all = MagicMock(side_effect=Exception("boom"))
        rows = _rows_by_id(coord)
        assert rows["u1"]["human"] is True