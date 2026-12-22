"""Sensor platform for HAGym."""
from __future__ import annotations
import inspect
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfLength, UnitOfMass, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    LEGACY_USER_ID,
    METRIC_TYPE_BODYWEIGHT,
    METRIC_TYPE_CARDIO,
    METRIC_TYPE_DISTANCE,
    METRIC_TYPE_DURATION,
    METRIC_TYPE_HOLD,
    METRIC_TYPE_STRENGTH,
)
from .coordinator import HAFitnessCoordinator
from .muscle_activity import DEFAULT_PERIOD as MUSCLE_ACTIVITY_DEFAULT_PERIOD
from .muscle_progress import (
    DEFAULT_MIN_TREND_DAYS,
    DEFAULT_MIN_TREND_SPAN_DAYS,
    DEFAULT_WINDOW_DAYS,
)
from .strength import DATA_QUALITY_L2, DATA_QUALITY_L3
from .standards import CLASSIFIABLE_PATTERNS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up HAGym sensors from a config entry."""
    coordinator: HAFitnessCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        HAFitnessStatusSensor(coordinator, entry),
        HAFitnessCurrentUserIdSensor(coordinator, entry),
        HAFitnessActiveExerciseSensor(coordinator, entry),
        HAFitnessCurrentSetNumberSensor(coordinator, entry),
        HAFitnessLastSetSensor(coordinator, entry),
        HAFitnessCurrentSetVolumeSensor(coordinator, entry),
        HAFitnessActiveWorkoutSummarySensor(coordinator, entry),
        HAFitnessTotalVolumeSensor(coordinator, entry),
        HAFitnessTotalSetsSensor(coordinator, entry),
        HAFitnessTotalWorkoutsSensor(coordinator, entry),
        HAFitnessRecentSetsSensor(coordinator, entry),
        HAFitnessPersonalTotalVolumeSensor(coordinator, entry),
        HAFitnessPersonalTotalSetsSensor(coordinator, entry),
        HAFitnessPersonalTotalWorkoutsSensor(coordinator, entry),
        HAFitnessPersonalRecentSetsSensor(coordinator, entry),
        HAFitnessPersonalRecentWorkoutsSensor(coordinator, entry),
        HAFitnessHouseholdTotalVolumeSensor(coordinator, entry),
        HAFitnessHouseholdTotalSetsSensor(coordinator, entry),
        HAFitnessHouseholdTotalWorkoutsSensor(coordinator, entry),
        HAFitnessHouseholdRecentSetsSensor(coordinator, entry),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="personal", metric_key="strength_volume"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="personal", metric_key="activity_load"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="personal", metric_key="duration_minutes"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="personal", metric_key="distance_km"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="personal", metric_key="reps"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="personal", metric_key="sets"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="household", metric_key="strength_volume"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="household", metric_key="activity_load"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="household", metric_key="duration_minutes"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="household", metric_key="distance_km"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="household", metric_key="reps"
        ),
        HAFitnessCoreTotalSensor(
            coordinator, entry, scope="household", metric_key="sets"
        ),
        HAFitnessPersonalDailyMetricStatisticsSensor(coordinator, entry),
        HAFitnessHouseholdDailyMetricStatisticsSensor(coordinator, entry),
        HAFitnessPersonalWeeklySummarySensor(coordinator, entry),
        HAFitnessPersonalWeeklyExerciseStatisticsSensor(coordinator, entry),
        HAFitnessPersonalWeeklyMuscleGroupStatisticsSensor(coordinator, entry),
        HAFitnessPersonalWeeklyVolumeHistorySensor(coordinator, entry),
        HAFitnessPersonalWeeklyMetricHistorySensor(coordinator, entry),
        HAFitnessPersonalTrainingBalanceSensor(coordinator, entry),
        HAFitnessHouseholdWeeklySummarySensor(coordinator, entry),
        HAFitnessHouseholdWeeklyMetricHistorySensor(coordinator, entry),
        HAFitnessExerciseCatalogSensor(coordinator, entry),
        HAFitnessExerciseStatisticsSensor(coordinator, entry),
        HAFitnessEquipmentCatalogSensor(coordinator, entry),
        HAFitnessEquipmentStatisticsSensor(coordinator, entry),
        HAFitnessMuscleGroupStatisticsSensor(coordinator, entry),
    ]

    for exercise_id in coordinator.enabled_exercise_ids:
        entities.extend(_build_exercise_metric_entities(coordinator, entry, exercise_id))

    for equipment_id in coordinator.enabled_equipment_ids:
        entities.append(HAFitnessEquipmentLastSetSensor(coordinator, entry, equipment_id))
        entities.append(HAFitnessEquipmentPersonalVolumeSensor(coordinator, entry, equipment_id))
        entities.append(HAFitnessEquipmentHouseholdVolumeSensor(coordinator, entry, equipment_id))
        entities.append(HAFitnessEquipmentTotalVolumeSensor(coordinator, entry, equipment_id))
        entities.append(HAFitnessEquipmentTotalSetsSensor(coordinator, entry, equipment_id))

    for muscle_group_id in coordinator.enabled_muscle_group_ids:
        entities.append(HAFitnessMuscleGroupTotalVolumeSensor(coordinator, entry, muscle_group_id))
        entities.append(HAFitnessMuscleGroupPersonalVolumeSensor(coordinator, entry, muscle_group_id))
        entities.append(HAFitnessMuscleGroupHouseholdVolumeSensor(coordinator, entry, muscle_group_id))
        entities.append(HAFitnessMuscleGroupTotalSetsSensor(coordinator, entry, muscle_group_id))
        entities.append(HAFitnessMuscleGroupLastUsedSensor(coordinator, entry, muscle_group_id))
        entities.append(HAFitnessMuscleGroupTopExerciseSensor(coordinator, entry, muscle_group_id))

    # --- Per-user sensors: one set for every HUMAN HA user with HAGym data ---
    for user in await coordinator.list_persons():
        if not user.get("in_hagym") or not user.get("human"):
            continue
        entities.extend(_build_per_user_entities(coordinator, entry, user))
        entities.extend(_build_per_user_body_metric_entities(coordinator, entry, user))
        entities.extend(_build_per_user_body_goal_entities(coordinator, entry, user))
        entities.extend(_build_per_user_strength_goal_entities(coordinator, entry, user))
        entities.extend(_build_per_user_strength_level_entities(coordinator, entry, user))
        entities.extend(_build_per_user_muscle_progress_entities(coordinator, entry, user))
        entities.extend(_build_per_user_muscle_activity_entities(coordinator, entry, user))
        entities.extend(_build_per_user_load_entities(coordinator, entry, user))
        for exercise_id in coordinator.enabled_exercise_ids:
            entities.extend(_build_per_user_exercise_entities(coordinator, entry, user, exercise_id))
        for equipment_id in coordinator.enabled_equipment_ids:
            entities.extend(_build_per_user_equipment_entities(coordinator, entry, user, equipment_id))
        for muscle_group_id in coordinator.enabled_muscle_group_ids:
            entities.extend(_build_per_user_muscle_group_entities(coordinator, entry, user, muscle_group_id))

    async_add_entities(entities)

    # --- P0#1: runtime entity adder (no config-entry reload needed) ---
    runtime_added_exercise_ids: set[str] = set()

    async def _add_runtime_exercise_entities(exercise_id: str) -> None:
        """Add entities for a newly added exercise without reloading the entry."""
        if exercise_id in runtime_added_exercise_ids:
            return
        if exercise_id not in coordinator.enabled_exercise_ids:
            return
        runtime_added_exercise_ids.add(exercise_id)
        new_entities: list[SensorEntity] = []
        new_entities.extend(_build_exercise_metric_entities(coordinator, entry, exercise_id))
        for user in await coordinator.list_persons():
            if not user.get("in_hagym") or not user.get("human"):
                continue
            new_entities.extend(_build_per_user_exercise_entities(coordinator, entry, user, exercise_id))
        if new_entities:
            # AddEntitiesCallback is a sync @callback in HA (returns None); some
            # setups may pass an async callable. Handle both without awaiting None.
            result = async_add_entities(new_entities)
            if inspect.isawaitable(result):
                await result

    coordinator.set_runtime_entity_adder(_add_runtime_exercise_entities)

    # --- Body-goal entities: added lazily when save_body_goal creates a new pair ---
    added_goal_pairs: set[tuple[str, str]] = set()

    async def _add_runtime_body_goal_entities(user_id: str) -> None:
        """Add goal sensors for (user, metric) pairs that gained a goal at runtime."""
        goals = coordinator.get_user_body_goals(user_id)
        if not goals:
            return
        user_dict: dict[str, Any] | None = None
        for user in await coordinator.list_persons():
            if user.get("id") == user_id:
                user_dict = user
                break
        if user_dict is None or not user_dict.get("human"):
            return
        new_entities: list[SensorEntity] = []
        for metric_key in goals:
            if metric_key not in _BODY_GOAL_METRICS:
                continue
            if (user_id, metric_key) in added_goal_pairs:
                continue
            added_goal_pairs.add((user_id, metric_key))
            new_entities.append(
                HAFitnessBodyGoalSensor(coordinator, entry, user_dict, metric_key)
            )
        if new_entities:
            result = async_add_entities(new_entities)
            if inspect.isawaitable(result):
                await result

    coordinator.set_runtime_goal_entity_adder(_add_runtime_body_goal_entities)

    # --- Strength-goal entities: added lazily when save_strength_goal creates a new pair ---
    added_strength_goal_pairs: set[tuple[str, str]] = set()

    async def _add_runtime_strength_goal_entities(user_id: str) -> None:
        """Add strength-goal sensors for (user, exercise) pairs that gained a goal."""
        goals = coordinator.get_user_strength_goals(user_id)
        if not goals:
            return
        user_dict: dict[str, Any] | None = None
        for user in await coordinator.list_persons():
            if user.get("id") == user_id:
                user_dict = user
                break
        if user_dict is None or not user_dict.get("human"):
            return
        new_entities: list[SensorEntity] = []
        for exercise_id in goals:
            if (user_id, exercise_id) in added_strength_goal_pairs:
                continue
            added_strength_goal_pairs.add((user_id, exercise_id))
            new_entities.append(
                HAFitnessStrengthGoalSensor(coordinator, entry, user_dict, exercise_id)
            )
        if new_entities:
            result = async_add_entities(new_entities)
            if inspect.isawaitable(result):
                await result

    coordinator.set_runtime_strength_goal_entity_adder(_add_runtime_strength_goal_entities)


class _HAFitnessSensorBase(SensorEntity):
    """Base class for HAGym sensors."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        self._coordinator = coordinator
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.display_name,
            manufacturer="HAGym",
            model="HAGym Tracker",
            entry_type="service",
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to coordinator updates."""
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()


class HAFitnessStatusSensor(_HAFitnessSensorBase):
    """Sensor reporting current workout status."""

    _attr_translation_key = "status"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_status"

    @property
    def native_value(self) -> str:
        return self._coordinator.workout_state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "workout_active": self._coordinator.is_workout_active,
            "input_enabled": self._coordinator.is_workout_active,
            "selection_required": True,
            "confirmation_action": self._coordinator.pending_confirmation_action,
            "confirmation_expires_at": self._coordinator.pending_confirmation_expires_at,
            "confirmation_seconds_remaining": self._coordinator.confirmation_seconds_remaining,
        }


class HAFitnessCurrentUserIdSensor(_HAFitnessSensorBase):
    """Sensor for the currently resolved user id."""

    _attr_translation_key = "current_user_id"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_user_id"

    @property
    def native_value(self) -> str:
        return self._coordinator.current_user_id or LEGACY_USER_ID


class HAFitnessActiveExerciseSensor(_HAFitnessSensorBase):
    """Sensor reporting the currently selected exercise."""

    _attr_translation_key = "active_exercise_sensor"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_active_exercise_sensor"

    @property
    def native_value(self) -> str:
        return self._coordinator.active_exercise_display or "none"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "active_exercise_id": self._coordinator.active_exercise,
            "metric_type": self._coordinator.active_exercise_metric_type,
            "workout_active": self._coordinator.is_workout_active,
            "doppel_zaehlen": self._coordinator.exercise_double_count(self._coordinator.active_exercise),
        }


class HAFitnessCurrentSetNumberSensor(_HAFitnessSensorBase):
    """Sensor reporting the current set number in the active workout."""

    _attr_translation_key = "current_set_number"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_set_number"

    @property
    def native_value(self) -> int:
        return self._coordinator.current_set_number


class HAFitnessLastSetSensor(_HAFitnessSensorBase):
    """Sensor reporting the summary of the last saved set."""

    _attr_translation_key = "last_set"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_last_set"

    @property
    def native_value(self) -> str:
        return self._coordinator.last_set_summary or "none"


class HAFitnessCurrentSetVolumeSensor(_HAFitnessSensorBase):
    """Sensor reporting weight × reps for the current set inputs."""

    _attr_translation_key = "current_set_volume"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_set_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.weight * self._coordinator.reps


class HAFitnessActiveWorkoutSummarySensor(_HAFitnessSensorBase):
    """Sensor providing a summary of the active workout state."""

    _attr_translation_key = "active_workout_summary"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_active_workout_summary"

    @property
    def native_value(self) -> str:
        coord = self._coordinator
        if not coord.is_workout_active:
            return "inactive"
        return coord.active_exercise_display or "active"

    @property
    def extra_state_attributes(self) -> dict:
        coord = self._coordinator
        return {
            "current_user_id": coord.current_user_id,
            "selected_user_id": coord.selected_user_id,
            "workout_state": coord.workout_state,
            "current_workout_id": coord.current_workout_id,
            "current_workout_started_at": coord.current_workout_started_at,
            "active_exercise": coord.active_exercise_display,
            "active_exercise_id": coord.active_exercise,
            "active_exercise_metric_type": coord.active_exercise_metric_type,
            "active_equipment": coord.active_equipment_display,
            "active_equipment_id": coord.active_equipment,
            "weight": coord.weight,
            "reps": coord.reps,
            "notes": coord.notes,
            "duration_minutes": coord.duration_minutes,
            "distance_km": coord.distance_km,
            "calories": coord.calories,
            "steps": coord.steps,
            "avg_heart_rate": coord.avg_heart_rate,
            "max_heart_rate": coord.max_heart_rate,
            "added_weight": coord.added_weight,
            "intensity": coord.intensity,
            "current_set_number": coord.current_set_number,
            "current_set_volume": coord.weight * coord.reps,
            "last_set_summary": coord.last_set_summary,
            "total_volume": coord.total_volume,
            "total_sets": coord.total_sets,
            "total_workouts": coord.total_workouts,
            "confirmation_action": coord.pending_confirmation_action,
            "confirmation_expires_at": coord.pending_confirmation_expires_at,
            "confirmation_seconds_remaining": coord.confirmation_seconds_remaining,
        }


class HAFitnessTotalVolumeSensor(_HAFitnessSensorBase):
    """Sensor for persisted total training volume (all users)."""

    _attr_translation_key = "total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_total_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.total_volume


class HAFitnessTotalSetsSensor(_HAFitnessSensorBase):
    """Sensor for persisted total set count (all users)."""

    _attr_translation_key = "total_sets"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_total_sets"

    @property
    def native_value(self) -> int:
        return self._coordinator.total_sets


class HAFitnessTotalWorkoutsSensor(_HAFitnessSensorBase):
    """Sensor for persisted total workout count (all users)."""

    _attr_translation_key = "total_workouts"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_total_workouts"

    @property
    def native_value(self) -> int:
        return self._coordinator.total_workouts


class HAFitnessRecentSetsSensor(_HAFitnessSensorBase):
    """Sensor exposing recent sets for dashboard cards (all users)."""

    _attr_translation_key = "recent_sets"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_recent_sets"

    @property
    def native_value(self) -> int:
        return len(self._coordinator.recent_sets)

    @property
    def extra_state_attributes(self) -> dict:
        return {"recent_sets": self._coordinator.recent_sets}


class HAFitnessPersonalTotalVolumeSensor(_HAFitnessSensorBase):
    """Sensor for personal total volume."""

    _attr_translation_key = "personal_total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_total_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.personal_total_volume


class HAFitnessPersonalTotalSetsSensor(_HAFitnessSensorBase):
    """Sensor for personal total sets."""

    _attr_translation_key = "personal_total_sets"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_total_sets"

    @property
    def native_value(self) -> int:
        return self._coordinator.personal_total_sets


class HAFitnessPersonalTotalWorkoutsSensor(_HAFitnessSensorBase):
    """Sensor for personal total workouts."""

    _attr_translation_key = "personal_total_workouts"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_total_workouts"

    @property
    def native_value(self) -> int:
        return self._coordinator.personal_total_workouts


class HAFitnessPersonalRecentSetsSensor(_HAFitnessSensorBase):
    """Sensor for personal recent set list."""

    _attr_translation_key = "personal_recent_sets"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_recent_sets"

    @property
    def native_value(self) -> int:
        return len(self._coordinator.personal_recent_sets)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "selected_user_id": self._coordinator.selected_user_id,
            "recent_sets": self._coordinator.personal_recent_sets,
        }


class HAFitnessHouseholdTotalVolumeSensor(_HAFitnessSensorBase):
    """Sensor for household total volume."""

    _attr_translation_key = "household_total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_total_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.household_total_volume

    @property
    def extra_state_attributes(self) -> dict:
        return {"included_user_ids": self._coordinator.included_user_ids}


class HAFitnessHouseholdTotalSetsSensor(_HAFitnessSensorBase):
    """Sensor for household total sets."""

    _attr_translation_key = "household_total_sets"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_total_sets"

    @property
    def native_value(self) -> int:
        return self._coordinator.household_total_sets


class HAFitnessHouseholdTotalWorkoutsSensor(_HAFitnessSensorBase):
    """Sensor for household total workouts."""

    _attr_translation_key = "household_total_workouts"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_total_workouts"

    @property
    def native_value(self) -> int:
        return self._coordinator.household_total_workouts


class HAFitnessHouseholdRecentSetsSensor(_HAFitnessSensorBase):
    """Sensor for household recent set list."""

    _attr_translation_key = "household_recent_sets"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_recent_sets"

    @property
    def native_value(self) -> int:
        return len(self._coordinator.household_recent_sets)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "included_user_ids": self._coordinator.included_user_ids,
            "recent_sets": self._coordinator.household_recent_sets,
        }


class HAFitnessPersonalRecentWorkoutsSensor(_HAFitnessSensorBase):
    """Sensor exposing recent personal workouts as one aggregate attribute payload."""

    _attr_translation_key = "personal_recent_workouts"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_recent_workouts"

    @property
    def native_value(self) -> int:
        return len(self._coordinator.get_recent_workouts())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "user_id": self._coordinator.get_recent_workouts_user_id(),
            "limit": self._coordinator.get_recent_workouts_limit(),
            "workouts": self._coordinator.get_recent_workouts(),
        }


class HAFitnessCoreTotalSensor(_HAFitnessSensorBase):
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        *,
        scope: str,
        metric_key: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._scope = scope
        self._metric_key = metric_key
        self._attr_translation_key = f"{scope}_core_total_{metric_key}"
        self._attr_unique_id = f"{entry.entry_id}_{scope}_core_total_{metric_key}"
        unit_map: dict[str, str | None] = {
            "strength_volume": UnitOfMass.KILOGRAMS,
            "activity_load": "load",
            "duration_minutes": UnitOfTime.MINUTES,
            "distance_km": UnitOfLength.KILOMETERS,
            "reps": None,
            "sets": None,
        }
        self._attr_native_unit_of_measurement = unit_map.get(metric_key)

    def _stats(self) -> dict[str, Any]:
        if self._scope == "household":
            return self._coordinator.get_household_core_total_statistics()
        return self._coordinator.get_personal_core_total_statistics()

    @property
    def native_value(self) -> float | int:
        stats = self._stats()
        if self._metric_key == "strength_volume":
            return float(stats.get("total_strength_volume", 0.0))
        if self._metric_key == "activity_load":
            return float(stats.get("total_activity_load", 0.0))
        if self._metric_key == "duration_minutes":
            return float(stats.get("total_duration_seconds", 0)) / 60.0
        if self._metric_key == "distance_km":
            return float(stats.get("total_distance_m", 0.0)) / 1000.0
        if self._metric_key == "reps":
            return int(stats.get("total_reps", 0))
        if self._metric_key == "sets":
            return int(stats.get("total_sets", 0))
        return 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        stats = self._stats()
        attrs: dict[str, Any] = {
            "scope": self._scope,
            "metric": self._metric_key,
            "last_updated_from_logs": stats.get("last_updated_from_logs"),
            "note": stats.get(
                "note",
                "Totals can decrease when workouts or entries are edited/deleted.",
            ),
        }
        if self._scope == "household":
            attrs["included_user_ids"] = stats.get("included_user_ids")
        else:
            attrs["user_id"] = stats.get("user_id")
        return attrs


class HAFitnessPersonalDailyMetricStatisticsSensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_daily_metric_statistics"
    _attr_native_unit_of_measurement = "load"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_daily_metric_statistics"

    @property
    def native_value(self) -> float:
        payload = self._coordinator.get_personal_daily_metric_statistics()
        days = list(payload.get("days") or [])
        if not days:
            return 0.0
        return float(days[-1].get("total_activity_load_score", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_personal_daily_metric_statistics())


class HAFitnessHouseholdDailyMetricStatisticsSensor(_HAFitnessSensorBase):
    _attr_translation_key = "household_daily_metric_statistics"
    _attr_native_unit_of_measurement = "load"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_daily_metric_statistics"

    @property
    def native_value(self) -> float:
        payload = self._coordinator.get_household_daily_metric_statistics()
        days = list(payload.get("days") or [])
        if not days:
            return 0.0
        return float(days[-1].get("total_activity_load_score", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_household_daily_metric_statistics())


class HAFitnessPersonalWeeklySummarySensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_weekly_summary"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_weekly_summary"

    @property
    def native_value(self) -> float:
        return float(self._coordinator.get_personal_weekly_summary().get("total_volume", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_personal_weekly_summary())


class HAFitnessPersonalWeeklyExerciseStatisticsSensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_weekly_exercise_statistics"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{entry.entry_id}_personal_weekly_exercise_statistics"
        )

    @property
    def native_value(self) -> int:
        payload = self._coordinator.get_personal_weekly_exercise_statistics()
        return int(payload.get("exercise_count", len(list(payload.get("exercises", [])))))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_personal_weekly_exercise_statistics())


class HAFitnessPersonalWeeklyMuscleGroupStatisticsSensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_weekly_muscle_group_statistics"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{entry.entry_id}_personal_weekly_muscle_group_statistics"
        )

    @property
    def native_value(self) -> float:
        return float(
            self._coordinator.get_personal_weekly_muscle_group_statistics().get(
                "total_volume", 0.0
            )
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_personal_weekly_muscle_group_statistics())


class HAFitnessPersonalTrainingBalanceSensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_training_balance"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_training_balance"

    @property
    def native_value(self) -> str:
        return str(
            self._coordinator.get_personal_training_balance().get(
                "state", "insufficient_data"
            )
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        balance = dict(self._coordinator.get_personal_training_balance())
        balance.pop("state", None)
        return balance


class HAFitnessPersonalWeeklyVolumeHistorySensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_weekly_volume_history"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_weekly_volume_history"

    @property
    def native_value(self) -> float:
        payload = self._coordinator.get_personal_weekly_volume_history()
        weeks = list(payload.get("weeks") or [])
        if not weeks:
            return 0.0
        return float(weeks[-1].get("categorized_volume_total", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_personal_weekly_volume_history())


class HAFitnessHouseholdWeeklySummarySensor(_HAFitnessSensorBase):
    _attr_translation_key = "household_weekly_summary"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_weekly_summary"

    @property
    def native_value(self) -> float:
        return float(self._coordinator.get_household_weekly_summary().get("total_volume", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_household_weekly_summary())


class HAFitnessPersonalWeeklyMetricHistorySensor(_HAFitnessSensorBase):
    _attr_translation_key = "personal_weekly_metric_history"
    _attr_native_unit_of_measurement = "load"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_personal_weekly_metric_history"

    @property
    def native_value(self) -> float:
        payload = self._coordinator.get_personal_weekly_metric_history()
        weeks = list(payload.get("weeks") or [])
        if not weeks:
            return 0.0
        return float(weeks[-1].get("total_load_score", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_personal_weekly_metric_history())


class HAFitnessHouseholdWeeklyMetricHistorySensor(_HAFitnessSensorBase):
    _attr_translation_key = "household_weekly_metric_history"
    _attr_native_unit_of_measurement = "load"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_household_weekly_metric_history"

    @property
    def native_value(self) -> float:
        payload = self._coordinator.get_household_weekly_metric_history()
        weeks = list(payload.get("weeks") or [])
        if not weeks:
            return 0.0
        return float(weeks[-1].get("total_load_score", 0.0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._coordinator.get_household_weekly_metric_history())


class HAFitnessExerciseCatalogSensor(_HAFitnessSensorBase):
    """Sensor exposing full exercise catalog for dashboard/debug use."""

    _attr_translation_key = "exercise_catalog"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_exercise_catalog"

    @property
    def native_value(self) -> int:
        return len(
            [row for row in self._coordinator.exercises if int(row.get("enabled", 1)) == 1]
        )

    @property
    def extra_state_attributes(self) -> dict:
        exercises = [_exercise_row_payload(self._coordinator, row) for row in self._coordinator.exercises]
        enabled_exercises = [row for row in exercises if row["enabled"]]
        disabled_exercises = [row for row in exercises if not row["enabled"]]
        return {
            "exercises": exercises,
            "enabled_exercises": enabled_exercises,
            "disabled_exercises": disabled_exercises,
        }


class HAFitnessExerciseStatisticsSensor(_HAFitnessSensorBase):
    """Sensor exposing grouped per-exercise global/personal/household stats."""

    _attr_translation_key = "exercise_statistics"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_exercise_statistics"

    @property
    def native_value(self) -> int:
        return len(self._coordinator.exercise_statistics)

    @property
    def extra_state_attributes(self) -> dict:
        return {"by_exercise": self._coordinator.exercise_statistics}


class HAFitnessEquipmentCatalogSensor(_HAFitnessSensorBase):
    """Sensor exposing full equipment catalog."""

    _attr_translation_key = "equipment_catalog"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_equipment_catalog"

    @property
    def native_value(self) -> int:
        return len([row for row in self._coordinator.equipment if int(row.get("enabled", 1)) == 1])

    @property
    def extra_state_attributes(self) -> dict:
        rows = [_equipment_row_payload(row) for row in self._coordinator.equipment]
        enabled_rows = [row for row in rows if row["enabled"]]
        disabled_rows = [row for row in rows if not row["enabled"]]
        exercise_mapping: dict[str, list[str]] = {}
        for exercise in self._coordinator.exercises:
            linked = [
                str(item)
                for item in (exercise.get("equipment_ids") or [])
                if str(item).strip()
            ]
            if not linked:
                legacy = str(exercise.get("equipment_id") or "").strip()
                if legacy:
                    linked = [legacy]
            for equipment_id in linked:
                exercise_mapping.setdefault(equipment_id, []).append(
                    str(exercise.get("id") or "")
                )
        return {
            "equipment": rows,
            "enabled_equipment": enabled_rows,
            "disabled_equipment": disabled_rows,
            "exercise_mapping": exercise_mapping,
        }


class HAFitnessEquipmentStatisticsSensor(_HAFitnessSensorBase):
    """Sensor exposing grouped per-equipment global/personal/household stats."""

    _attr_translation_key = "equipment_statistics"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_equipment_statistics"

    @property
    def native_value(self) -> int:
        return len(
            [
                row
                for row in self._coordinator.equipment_statistics
                if int(row.get("total_sets", 0)) > 0
            ]
        )

    @property
    def extra_state_attributes(self) -> dict:
        return {"by_equipment": self._coordinator.equipment_statistics}


class HAFitnessMuscleGroupStatisticsSensor(_HAFitnessSensorBase):
    """Sensor exposing grouped per-muscle-group global/personal/household stats."""

    _attr_translation_key = "muscle_group_statistics"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_muscle_group_statistics"

    @property
    def native_value(self) -> int:
        return len(
            [
                row
                for row in self._coordinator.muscle_group_statistics
                if float(row.get("total_volume", 0.0)) > 0.0
            ]
        )

    @property
    def extra_state_attributes(self) -> dict:
        return {"by_muscle_group": self._coordinator.muscle_group_statistics}


class _HAFitnessMuscleGroupSensorBase(SensorEntity):
    """Base class for muscle-group-specific sensors."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str
    ) -> None:
        self._coordinator = coordinator
        self._muscle_group_id = muscle_group_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id, "muscle_group", muscle_group_id)},
            name=coordinator.muscle_group_display_name(muscle_group_id),
            manufacturer="HAGym",
            model="HAGym Muscle Group",
            via_device=(DOMAIN, entry.entry_id),
            entry_type="service",
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        row = self._coordinator.get_muscle_group(self._muscle_group_id)
        if row is None:
            return False
        return int(row.get("enabled", 1)) == 1

    def _stats(self) -> dict[str, Any]:
        return self._coordinator.get_muscle_group_statistics(self._muscle_group_id)


class HAFitnessMuscleGroupTotalVolumeSensor(_HAFitnessMuscleGroupSensorBase):
    _attr_translation_key = "total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str) -> None:
        super().__init__(coordinator, entry, muscle_group_id)
        self._attr_unique_id = f"{entry.entry_id}_{muscle_group_id}_total_volume"

    @property
    def native_value(self) -> float:
        return float(self._stats().get("total_volume", 0.0))


class HAFitnessMuscleGroupPersonalVolumeSensor(_HAFitnessMuscleGroupSensorBase):
    _attr_translation_key = "personal_total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str) -> None:
        super().__init__(coordinator, entry, muscle_group_id)
        self._attr_unique_id = f"{entry.entry_id}_{muscle_group_id}_personal_total_volume"

    @property
    def native_value(self) -> float:
        return float(self._stats().get("personal_volume", 0.0))


class HAFitnessMuscleGroupHouseholdVolumeSensor(_HAFitnessMuscleGroupSensorBase):
    _attr_translation_key = "household_total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str) -> None:
        super().__init__(coordinator, entry, muscle_group_id)
        self._attr_unique_id = f"{entry.entry_id}_{muscle_group_id}_household_total_volume"

    @property
    def native_value(self) -> float:
        return float(self._stats().get("household_volume", 0.0))


class HAFitnessMuscleGroupTotalSetsSensor(_HAFitnessMuscleGroupSensorBase):
    _attr_translation_key = "total_sets"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str) -> None:
        super().__init__(coordinator, entry, muscle_group_id)
        self._attr_unique_id = f"{entry.entry_id}_{muscle_group_id}_total_sets"

    @property
    def native_value(self) -> int:
        return int(self._stats().get("total_sets", 0))


class HAFitnessMuscleGroupLastUsedSensor(_HAFitnessMuscleGroupSensorBase):
    _attr_translation_key = "last_used"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str) -> None:
        super().__init__(coordinator, entry, muscle_group_id)
        self._attr_unique_id = f"{entry.entry_id}_{muscle_group_id}_last_used"

    @property
    def native_value(self) -> str | None:
        value = self._stats().get("last_used")
        return str(value) if value else None


class HAFitnessMuscleGroupTopExerciseSensor(_HAFitnessMuscleGroupSensorBase):
    _attr_translation_key = "top_exercise"

    def __init__(self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, muscle_group_id: str) -> None:
        super().__init__(coordinator, entry, muscle_group_id)
        self._attr_unique_id = f"{entry.entry_id}_{muscle_group_id}_top_exercise"

    @property
    def native_value(self) -> str:
        top_exercise = self._stats().get("top_exercise")
        if not isinstance(top_exercise, dict):
            return "none"
        exercise_id = str(top_exercise.get("exercise_id") or "")
        if not exercise_id:
            return "none"
        return self._coordinator.exercise_display_name(exercise_id)

    @property
    def extra_state_attributes(self) -> dict:
        top_exercise = self._stats().get("top_exercise")
        return {"top_exercise": top_exercise} if isinstance(top_exercise, dict) else {}


class _HAFitnessEquipmentSensorBase(SensorEntity):
    """Base class for equipment-specific sensors."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, equipment_id: str
    ) -> None:
        self._coordinator = coordinator
        self._equipment_id = equipment_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id, equipment_id)},
            name=coordinator.equipment_display_name(equipment_id),
            manufacturer="HAGym",
            model="HAGym Equipment",
            suggested_area=coordinator.equipment_location(equipment_id),
            entry_type="service",
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to coordinator updates."""
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self._coordinator.equipment_enabled(self._equipment_id)


class HAFitnessEquipmentLastSetSensor(_HAFitnessEquipmentSensorBase):
    """Sensor reporting last set summary for one equipment runtime state."""

    _attr_translation_key = "last_set"

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, equipment_id: str
    ) -> None:
        super().__init__(coordinator, entry, equipment_id)
        self._attr_unique_id = f"{entry.entry_id}_{equipment_id}_last_set"

    @property
    def native_value(self) -> str:
        return self._coordinator.get_equipment_last_set_summary(self._equipment_id) or "none"


class HAFitnessEquipmentPersonalVolumeSensor(_HAFitnessEquipmentSensorBase):
    """Sensor for personal volume total on one equipment."""

    _attr_translation_key = "personal_total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, equipment_id: str
    ) -> None:
        super().__init__(coordinator, entry, equipment_id)
        self._attr_unique_id = f"{entry.entry_id}_{equipment_id}_personal_total_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.get_equipment_personal_volume(self._equipment_id)


class HAFitnessEquipmentHouseholdVolumeSensor(_HAFitnessEquipmentSensorBase):
    """Sensor for household volume total on one equipment."""

    _attr_translation_key = "household_total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, equipment_id: str
    ) -> None:
        super().__init__(coordinator, entry, equipment_id)
        self._attr_unique_id = f"{entry.entry_id}_{equipment_id}_household_total_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.get_equipment_household_volume(self._equipment_id)


class HAFitnessEquipmentTotalVolumeSensor(_HAFitnessEquipmentSensorBase):
    """Sensor for global total volume on one equipment."""

    _attr_translation_key = "total_volume"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, equipment_id: str
    ) -> None:
        super().__init__(coordinator, entry, equipment_id)
        self._attr_unique_id = f"{entry.entry_id}_{equipment_id}_total_volume"

    @property
    def native_value(self) -> float:
        return self._coordinator.get_equipment_total_volume(self._equipment_id)


class HAFitnessEquipmentTotalSetsSensor(_HAFitnessEquipmentSensorBase):
    """Sensor for global total set count on one equipment."""

    _attr_translation_key = "total_sets"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: HAFitnessCoordinator, entry: ConfigEntry, equipment_id: str
    ) -> None:
        super().__init__(coordinator, entry, equipment_id)
        self._attr_unique_id = f"{entry.entry_id}_{equipment_id}_total_sets"

    @property
    def native_value(self) -> int:
        return self._coordinator.get_equipment_total_sets(self._equipment_id)


class _ExerciseMetricBaseSensor(SensorEntity):
    """Base class for metric-type-aware exercise sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        exercise_id: str,
        *,
        translation_key: str,
        unique_id: str,
        scope: str,
    ) -> None:
        exercise_key = _exercise_key(exercise_id)
        self._coordinator = coordinator
        self._exercise_id = exercise_id
        self._scope = scope
        self._attr_translation_key = translation_key
        self._attr_unique_id = unique_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id, "exercise", exercise_key)},
            name=coordinator.exercise_display_name(exercise_id),
            manufacturer="HAGym",
            model="HAGym Exercise",
            via_device=(DOMAIN, entry.entry_id),
            entry_type="service",
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to coordinator updates."""
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self._coordinator.exercise_enabled(self._exercise_id)

    def _stats(self) -> dict[str, Any]:
        return self._coordinator.get_exercise_metric_statistics(
            self._exercise_id, self._scope
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes = self._coordinator.get_exercise_muscle_group_attributes(
            self._exercise_id
        )
        attributes["exercise_id"] = self._exercise_id
        attributes["metric_type"] = self._coordinator.exercise_metric_type(
            self._exercise_id
        )
        attributes["scope"] = self._scope
        return attributes


class HAFitnessExerciseMetricNumericSensor(_ExerciseMetricBaseSensor):
    """Numeric exercise sensor mapped to one stats field."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        exercise_id: str,
        *,
        translation_key: str,
        unique_id: str,
        scope: str,
        field: str,
        unit: str | None = None,
        state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT,
        multiplier: float = 1.0,
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            exercise_id,
            translation_key=translation_key,
            unique_id=unique_id,
            scope=scope,
        )
        self._field = field
        self._multiplier = float(multiplier)
        if unit is not None:
            self._attr_native_unit_of_measurement = unit
        if state_class is not None:
            self._attr_state_class = state_class

    @property
    def native_value(self) -> float:
        value = self._stats().get(self._field, 0.0)
        try:
            resolved = float(value)
        except (TypeError, ValueError):
            resolved = 0.0
        return resolved * self._multiplier


class HAFitnessExerciseMetricTextSensor(_ExerciseMetricBaseSensor):
    """Text exercise sensor for last entry/set summaries."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        exercise_id: str,
        *,
        translation_key: str,
        unique_id: str,
        scope: str,
        field: str,
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            exercise_id,
            translation_key=translation_key,
            unique_id=unique_id,
            scope=scope,
        )
        self._field = field

    @property
    def native_value(self) -> str:
        value = self._stats().get(self._field)
        if value is None:
            return "none"
        text = str(value).strip()
        return text if text else "none"


def _build_exercise_metric_entities(
    coordinator: HAFitnessCoordinator,
    entry: ConfigEntry,
    exercise_id: str,
) -> list[SensorEntity]:
    metric_type = coordinator.exercise_metric_type(exercise_id)
    exercise_key = _exercise_key(exercise_id)
    entities: list[SensorEntity] = []

    if metric_type == METRIC_TYPE_STRENGTH:
        entities.extend(
            [
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_volume",
                    unique_id=f"{entry.entry_id}_personal_volume_{exercise_key}_total",
                    scope="personal",
                    field="total_volume",
                    unit=UnitOfMass.KILOGRAMS,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_volume",
                    unique_id=f"{entry.entry_id}_household_volume_{exercise_key}_total",
                    scope="household",
                    field="total_volume",
                    unit=UnitOfMass.KILOGRAMS,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_pr",
                    unique_id=f"{entry.entry_id}_personal_pr_{exercise_key}",
                    scope="personal",
                    field="pr_weight",
                    unit=UnitOfMass.KILOGRAMS,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_pr",
                    unique_id=f"{entry.entry_id}_household_pr_{exercise_key}",
                    scope="household",
                    field="pr_weight",
                    unit=UnitOfMass.KILOGRAMS,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_sets",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_sets_{exercise_key}",
                    scope="personal",
                    field="total_sets",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_sets",
                    unique_id=f"{entry.entry_id}_exercise_household_total_sets_{exercise_key}",
                    scope="household",
                    field="total_sets",
                    unit="count",
                ),
                HAFitnessExerciseMetricTextSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_last_set",
                    unique_id=f"{entry.entry_id}_exercise_last_set_{exercise_key}",
                    scope="personal",
                    field="last_entry_summary",
                ),
            ]
        )
        return entities

    if metric_type == METRIC_TYPE_BODYWEIGHT:
        entities.extend(
            [
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_reps",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_reps_{exercise_key}",
                    scope="personal",
                    field="total_reps",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_reps",
                    unique_id=f"{entry.entry_id}_exercise_household_total_reps_{exercise_key}",
                    scope="household",
                    field="total_reps",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_reps",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_reps_{exercise_key}",
                    scope="personal",
                    field="best_reps",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_best_reps",
                    unique_id=f"{entry.entry_id}_exercise_household_best_reps_{exercise_key}",
                    scope="household",
                    field="best_reps",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_sets",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_sets_{exercise_key}",
                    scope="personal",
                    field="entry_count",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_sets",
                    unique_id=f"{entry.entry_id}_exercise_household_total_sets_{exercise_key}",
                    scope="household",
                    field="entry_count",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_load",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_load_{exercise_key}",
                    scope="personal",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_load",
                    unique_id=f"{entry.entry_id}_exercise_household_total_load_{exercise_key}",
                    scope="household",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricTextSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_last_entry",
                    unique_id=f"{entry.entry_id}_exercise_last_entry_{exercise_key}",
                    scope="personal",
                    field="last_entry_summary",
                ),
            ]
        )
        return entities

    if metric_type in (METRIC_TYPE_DURATION, METRIC_TYPE_HOLD):
        entities.extend(
            [
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_duration",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_duration_{exercise_key}",
                    scope="personal",
                    field="total_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_duration",
                    unique_id=f"{entry.entry_id}_exercise_household_total_duration_{exercise_key}",
                    scope="household",
                    field="total_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_duration",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_duration_{exercise_key}",
                    scope="personal",
                    field="best_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_best_duration",
                    unique_id=f"{entry.entry_id}_exercise_household_best_duration_{exercise_key}",
                    scope="household",
                    field="best_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_entries",
                    unique_id=f"{entry.entry_id}_exercise_personal_entries_{exercise_key}",
                    scope="personal",
                    field="entry_count",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_entries",
                    unique_id=f"{entry.entry_id}_exercise_household_entries_{exercise_key}",
                    scope="household",
                    field="entry_count",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_load",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_load_{exercise_key}",
                    scope="personal",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_load",
                    unique_id=f"{entry.entry_id}_exercise_household_total_load_{exercise_key}",
                    scope="household",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricTextSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_last_entry",
                    unique_id=f"{entry.entry_id}_exercise_last_entry_{exercise_key}",
                    scope="personal",
                    field="last_entry_summary",
                ),
            ]
        )
        return entities

    if metric_type == METRIC_TYPE_DISTANCE:
        entities.extend(
            [
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_distance",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_distance_{exercise_key}",
                    scope="personal",
                    field="total_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_distance",
                    unique_id=f"{entry.entry_id}_exercise_household_total_distance_{exercise_key}",
                    scope="household",
                    field="total_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_duration",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_duration_{exercise_key}",
                    scope="personal",
                    field="total_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_duration",
                    unique_id=f"{entry.entry_id}_exercise_household_total_duration_{exercise_key}",
                    scope="household",
                    field="total_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_distance",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_distance_{exercise_key}",
                    scope="personal",
                    field="best_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_best_distance",
                    unique_id=f"{entry.entry_id}_exercise_household_best_distance_{exercise_key}",
                    scope="household",
                    field="best_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_pace",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_pace_{exercise_key}",
                    scope="personal",
                    field="best_pace_seconds_per_km",
                    unit="min/km",
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_best_pace",
                    unique_id=f"{entry.entry_id}_exercise_household_best_pace_{exercise_key}",
                    scope="household",
                    field="best_pace_seconds_per_km",
                    unit="min/km",
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_load",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_load_{exercise_key}",
                    scope="personal",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_load",
                    unique_id=f"{entry.entry_id}_exercise_household_total_load_{exercise_key}",
                    scope="household",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricTextSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_last_entry",
                    unique_id=f"{entry.entry_id}_exercise_last_entry_{exercise_key}",
                    scope="personal",
                    field="last_entry_summary",
                ),
            ]
        )
        return entities

    if metric_type == METRIC_TYPE_CARDIO:
        entities.extend(
            [
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_duration",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_duration_{exercise_key}",
                    scope="personal",
                    field="total_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_duration",
                    unique_id=f"{entry.entry_id}_exercise_household_total_duration_{exercise_key}",
                    scope="household",
                    field="total_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_distance",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_distance_{exercise_key}",
                    scope="personal",
                    field="total_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_distance",
                    unique_id=f"{entry.entry_id}_exercise_household_total_distance_{exercise_key}",
                    scope="household",
                    field="total_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_calories",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_calories_{exercise_key}",
                    scope="personal",
                    field="total_calories",
                    unit="kcal",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_calories",
                    unique_id=f"{entry.entry_id}_exercise_household_total_calories_{exercise_key}",
                    scope="household",
                    field="total_calories",
                    unit="kcal",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_steps",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_steps_{exercise_key}",
                    scope="personal",
                    field="total_steps",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_steps",
                    unique_id=f"{entry.entry_id}_exercise_household_total_steps_{exercise_key}",
                    scope="household",
                    field="total_steps",
                    unit="count",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_avg_heart_rate",
                    unique_id=f"{entry.entry_id}_exercise_personal_avg_heart_rate_{exercise_key}",
                    scope="personal",
                    field="avg_heart_rate",
                    unit="bpm",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_max_heart_rate",
                    unique_id=f"{entry.entry_id}_exercise_personal_max_heart_rate_{exercise_key}",
                    scope="personal",
                    field="max_heart_rate",
                    unit="bpm",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_max_heart_rate",
                    unique_id=f"{entry.entry_id}_exercise_household_max_heart_rate_{exercise_key}",
                    scope="household",
                    field="max_heart_rate",
                    unit="bpm",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_total_load",
                    unique_id=f"{entry.entry_id}_exercise_personal_total_load_{exercise_key}",
                    scope="personal",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_total_load",
                    unique_id=f"{entry.entry_id}_exercise_household_total_load_{exercise_key}",
                    scope="household",
                    field="total_load_score",
                    unit="load",
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_duration",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_duration_{exercise_key}",
                    scope="personal",
                    field="best_duration_seconds",
                    unit=UnitOfTime.MINUTES,
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_distance",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_distance_{exercise_key}",
                    scope="personal",
                    field="best_distance_m",
                    unit=UnitOfLength.KILOMETERS,
                    multiplier=1.0 / 1000.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_personal_best_pace",
                    unique_id=f"{entry.entry_id}_exercise_personal_best_pace_{exercise_key}",
                    scope="personal",
                    field="best_pace_seconds_per_km",
                    unit="min/km",
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricNumericSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_household_best_pace",
                    unique_id=f"{entry.entry_id}_exercise_household_best_pace_{exercise_key}",
                    scope="household",
                    field="best_pace_seconds_per_km",
                    unit="min/km",
                    multiplier=1.0 / 60.0,
                ),
                HAFitnessExerciseMetricTextSensor(
                    coordinator,
                    entry,
                    exercise_id,
                    translation_key="exercise_last_entry",
                    unique_id=f"{entry.entry_id}_exercise_last_entry_{exercise_key}",
                    scope="personal",
                    field="last_entry_summary",
                ),
            ]
        )
        return entities

    # Custom / fallback metrics
    entities.extend(
        [
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_personal_entries",
                unique_id=f"{entry.entry_id}_exercise_personal_entries_{exercise_key}",
                scope="personal",
                field="entry_count",
                unit="count",
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_household_entries",
                unique_id=f"{entry.entry_id}_exercise_household_entries_{exercise_key}",
                scope="household",
                field="entry_count",
                unit="count",
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_personal_total_load",
                unique_id=f"{entry.entry_id}_exercise_personal_total_load_{exercise_key}",
                scope="personal",
                field="total_load_score",
                unit="load",
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_household_total_load",
                unique_id=f"{entry.entry_id}_exercise_household_total_load_{exercise_key}",
                scope="household",
                field="total_load_score",
                unit="load",
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_personal_total_duration",
                unique_id=f"{entry.entry_id}_exercise_personal_total_duration_{exercise_key}",
                scope="personal",
                field="total_duration_seconds",
                unit=UnitOfTime.MINUTES,
                multiplier=1.0 / 60.0,
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_household_total_duration",
                unique_id=f"{entry.entry_id}_exercise_household_total_duration_{exercise_key}",
                scope="household",
                field="total_duration_seconds",
                unit=UnitOfTime.MINUTES,
                multiplier=1.0 / 60.0,
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_personal_total_distance",
                unique_id=f"{entry.entry_id}_exercise_personal_total_distance_{exercise_key}",
                scope="personal",
                field="total_distance_m",
                unit=UnitOfLength.KILOMETERS,
                multiplier=1.0 / 1000.0,
            ),
            HAFitnessExerciseMetricNumericSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_household_total_distance",
                unique_id=f"{entry.entry_id}_exercise_household_total_distance_{exercise_key}",
                scope="household",
                field="total_distance_m",
                unit=UnitOfLength.KILOMETERS,
                multiplier=1.0 / 1000.0,
            ),
            HAFitnessExerciseMetricTextSensor(
                coordinator,
                entry,
                exercise_id,
                translation_key="exercise_last_entry",
                unique_id=f"{entry.entry_id}_exercise_last_entry_{exercise_key}",
                scope="personal",
                field="last_entry_summary",
            ),
        ]
    )
    return entities


def _exercise_key(exercise: str) -> str:
    return exercise.lower().replace(" ", "_").replace("-", "_")


def _exercise_row_payload(
    coordinator: HAFitnessCoordinator, row: dict[str, Any]
) -> dict[str, Any]:
    """Build normalized exercise catalog payload row with localized display name."""
    exercise_id = str(row.get("id") or "")
    return {
        "id": exercise_id,
        "display_name": coordinator.exercise_display_name(exercise_id),
        "name_en": row.get("name_en"),
        "name_de": row.get("name_de"),
        "muscle_group": row.get("muscle_group"),
        "equipment": row.get("equipment"),
        "equipment_id": row.get("equipment_id"),
        "metric_type": row.get("metric_type"),
        "enabled": int(row.get("enabled", 1)) == 1,
        "sort_order": int(row.get("sort_order", 0)),
        "created_at": row.get("created_at"),
    }


def _equipment_row_payload(row: dict[str, Any]) -> dict[str, Any]:
    equipment_id = str(row.get("id") or "")
    return {
        "id": equipment_id,
        "name": row.get("name"),
        "name_en": row.get("name_en"),
        "name_de": row.get("name_de"),
        "description": row.get("description"),
        "icon": row.get("icon"),
        "location": row.get("location"),
        "enabled": int(row.get("enabled", 1)) == 1,
        "sort_order": int(row.get("sort_order", 100)),
        "created_at": row.get("created_at"),
    }


# ---------------------------------------------------------------------------
# Per-user sensors: one entity set for every HA user with HAGym data
# ---------------------------------------------------------------------------

_BODY_METRIC_SPECS = {
    "height_cm": {
        "translation_key": "user_height_cm",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": UnitOfLength.CENTIMETERS,
    },
    "body_fat_pct": {
        "translation_key": "user_body_fat_pct",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
    },
    "muscle_mass_kg": {
        "translation_key": "user_muscle_mass_kg",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": UnitOfMass.KILOGRAMS,
    },
    "visceral_fat_level": {
        "translation_key": "user_visceral_fat_level",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": None,
    },
}


class HAFitnessBodyMetricSensor(_HAFitnessSensorBase):
    """One read-only sensor per user per body metric (InBody-style)."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        metric_key: str,
    ) -> None:
        super().__init__(coordinator, entry)
        spec = _BODY_METRIC_SPECS[metric_key]
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._user_name = user.get("display_name") or user["id"]
        self._metric_key = metric_key
        self._attr_unique_id = f"{entry.entry_id}_user_{self._user_id}_body_{metric_key}"
        self._attr_translation_key = spec["translation_key"]
        self._attr_state_class = spec["state_class"]
        self._attr_native_unit_of_measurement = spec["unit"]

    @property
    def name(self) -> str:
        """Append the owning user so per-user entities are distinguishable in lists."""
        base = super().name or ""
        return f"{base} · {self._coordinator.user_display_name(self._user_id)}"

    @property
    def native_value(self) -> float | None:
        """Return the newest value for this metric and user."""
        return self._coordinator.get_user_body_metric(self._user_id, self._metric_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose user_id, user_name and metric in the state attributes panel."""
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "metric": self._metric_key,
        }


_BODY_GOAL_METRICS = {
    "bodyweight": {
        "translation_key": "user_body_goal_bodyweight",
        "unit": UnitOfMass.KILOGRAMS,
    },
    "height_cm": {
        "translation_key": "user_body_goal_height_cm",
        "unit": UnitOfLength.CENTIMETERS,
    },
    "body_fat_pct": {
        "translation_key": "user_body_goal_body_fat_pct",
        "unit": "%",
    },
    "muscle_mass_kg": {
        "translation_key": "user_body_goal_muscle_mass_kg",
        "unit": UnitOfMass.KILOGRAMS,
    },
    "visceral_fat_level": {
        "translation_key": "user_body_goal_visceral_fat_level",
        "unit": None,
    },
}


class HAFitnessBodyGoalSensor(_HAFitnessSensorBase):
    """Read-only sensor exposing one target value (goal) per user per metric.

    Lazy by design: an entity exists only once a goal was saved via the
    ha_fitness.save_body_goal service. State = target value.
    """

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        metric_key: str,
    ) -> None:
        super().__init__(coordinator, entry)
        spec = _BODY_GOAL_METRICS[metric_key]
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._user_name = user.get("display_name") or user["id"]
        self._metric_key = metric_key
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_body_goal_{metric_key}"
        )
        self._attr_translation_key = spec["translation_key"]
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_native_unit_of_measurement = spec["unit"]

    @property
    def name(self) -> str:
        """Append the owning user so per-user entities are distinguishable in lists."""
        base = super().name or ""
        return f"{base} · {self._coordinator.user_display_name(self._user_id)}"

    @property
    def native_value(self) -> float | None:
        """Return the goal target value for this metric and user."""
        return self._coordinator.get_user_body_goals(self._user_id).get(self._metric_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose user_id, user_name, metric and is_goal for frontend discovery."""
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "metric": self._metric_key,
            "is_goal": True,
        }


def _build_per_user_body_goal_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build one goal sensor per saved goal for one user (lazy: none without goals)."""
    goals = coordinator.get_user_body_goals(user["id"])
    return [
        HAFitnessBodyGoalSensor(coordinator, entry, user, metric_key)
        for metric_key in goals
        if metric_key in _BODY_GOAL_METRICS
    ]


class HAFitnessStrengthGoalSensor(_HAFitnessSensorBase):
    """Read-only sensor exposing one strength goal (target weight x reps).

    Lazy by design: an entity exists only once a goal was saved via the
    ha_fitness.save_strength_goal service. State = target weight (kg);
    the target reps live in extra_state_attributes. Goal design (Lucas,
    20.12.2026): Gewicht x Wiederholungen.
    """

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        exercise_id: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._exercise_id = exercise_id
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_strength_goal_{exercise_id}"
        )
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS

    @property
    def name(self) -> str:
        """Exercise + owning user so per-user entities are distinguishable."""
        exercise_name = self._coordinator.exercise_display_name(self._exercise_id)
        user_name = self._coordinator.user_display_name(self._user_id)
        return f"{exercise_name} · {user_name}"

    @property
    def native_value(self) -> float | None:
        """Return the goal target weight (kg) for this exercise and user."""
        goal = self._coordinator.get_user_strength_goals(self._user_id).get(
            self._exercise_id
        )
        if not goal:
            return None
        return float(goal.get("target_weight"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose user/exercise/goal details for frontend discovery."""
        goal = self._coordinator.get_user_strength_goals(self._user_id).get(
            self._exercise_id, {}
        )
        projections = self._coordinator.get_user_projections(self._user_id)
        projection = (projections.get("strength_goals") or {}).get(
            self._exercise_id
        )
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "exercise_id": self._exercise_id,
            "exercise_name": self._coordinator.exercise_display_name(
                self._exercise_id
            ),
            "target_weight": goal.get("target_weight"),
            "target_reps": goal.get("target_reps"),
            "is_goal": True,
            "is_strength_goal": True,
            # Phase 2c: "noch X Trainings bis Ziel"-Projektion (None, wenn der
            # Stats-Cache für diese Lane noch leer ist).
            "projection": projection,
        }


def _build_per_user_strength_goal_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build one strength-goal sensor per saved goal for one user (lazy)."""
    goals = coordinator.get_user_strength_goals(user["id"])
    return [
        HAFitnessStrengthGoalSensor(coordinator, entry, user, exercise_id)
        for exercise_id in goals
    ]


class HAFitnessUserStrengthLevelSensor(_HAFitnessSensorBase):
    """Phase 3a: scientific strength level (1-5) for one user + big-3 pattern.

    The level classifies the user's e1RM/bodyweight ratio against the JSAMS
    2024 norm deciles (van den Hoek et al., doi:10.1016/j.jsams.2024.07.005)
    for the user's sex + UN age band: <20 / 20-40 / 40-70 / 70-90 / >=90
    percentile -> 1 Einsteiger / 2 Novize / 3 Fortgeschritten / 4 Stark /
    5 Elite. State = level (1-5); ``unknown`` when no profile / no e1RM /
    age < 12 yet (honest — never guess). Caveat in attributes: the reference
    population is drug-tested competitive powerlifters, not the general
    population.
    """

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        pattern: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._pattern = pattern
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_strength_level_{pattern}"
        )
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Pattern + owning user so per-user entities are distinguishable."""
        pattern_name = self._coordinator.exercise_display_name(self._pattern)
        user_name = self._coordinator.user_display_name(self._user_id)
        return f"Stärke-Level {pattern_name} · {user_name}"

    @property
    def native_value(self) -> int | None:
        """Return the strength level (1-5), or None (unknown) when unclassified."""
        bundle = self._coordinator.get_user_strength_levels(self._user_id).get(
            self._pattern
        )
        if not bundle:
            return None
        return int(bundle.get("level"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose level details, conservative auto-goal, milestones + caveat."""
        levels = self._coordinator.get_user_strength_levels(self._user_id)
        bundle = levels.get(self._pattern) or {}
        profile = self._coordinator.get_user_profile(self._user_id) or {}
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "pattern": self._pattern,
            "exercise_name": self._coordinator.exercise_display_name(self._pattern),
            "is_strength_level": True,
            "level": bundle.get("level"),
            "level_label": bundle.get("level_label"),
            "percentile": bundle.get("percentile"),
            "ratio": bundle.get("ratio"),
            "e1rm_kg": bundle.get("e1rm_kg"),
            "bodyweight_kg": bundle.get("bodyweight_kg"),
            "age_band": bundle.get("age_band"),
            "interpolated": bundle.get("interpolated"),
            "next_level": bundle.get("next_level"),
            "next_goal_weight_kg": bundle.get("next_goal_weight_kg"),
            "milestones": bundle.get("milestones", []),
            "caveat": bundle.get("caveat"),
            "profile_set": bool(profile),
            "profile_sex": profile.get("sex"),
            "profile_birth_year": profile.get("birth_year"),
            # Phase 3a.1: persönliche-Historie-Funfacts für dieses Muster.
            "history_funfacts": (
                self._coordinator.get_user_history_funfacts(self._user_id)
                .get("by_exercise", {})
                .get(self._pattern, {})
                .get("funfacts", [])
            ),
            # Strukturierte Historie für die Big-3-Card (Fact-Dots):
            # Erfüllungs-Logik ohne fragile String-Parsing der Funfact-Texte.
            "history_stats": (
                lambda stats: {
                    "since_start_pct": stats.get("since_start_pct"),
                    "first_e1rm": stats.get("first_e1rm"),
                    "has_pb": stats.get("pb") is not None,
                    "first_day": stats.get("first_day"),
                }
            )(
                self._coordinator.get_user_history_funfacts(self._user_id)
                .get("by_exercise", {})
                .get(self._pattern, {})
            ),
        }


class HAFitnessUserMuscleProgressSensor(_HAFitnessSensorBase):
    """Phase 3c: Muskelgruppen-Fortschritt für einen User-Lane.

    Zwei Achsen pro Muskelgruppe (Lucas-Freigabe 21.12.2026 "A und B"):
    A) relative Stärke-Ratio = e1RM / Körpergewicht (Max über die
       PRIMARY-Mappings der Gruppe) — ohne externe Normen über User
       hinweg vergleichbar.
    B) intra-indueller Trend = % Änderung des e1RM gegen das Maximum
       vor dem aktuellen Fenster (Default 28 Tage), über die mappings
       gewichtet auf die Gruppe aggregiert.

    State = Anzahl getrackter Muskelgruppen (0 wenn noch keine zugeordneten
    Daten). Ehrlich: ohne Körpergewicht keine Ratio, ohne Baseline kein
    Trend — das Bundle trägt die Details in den Attributen.
    """

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
    ) -> None:
        super().__init__(coordinator, entry)
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_muscle_progress"
        )
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Muskelgruppen-Fortschritt + owning user (per-user entities)."""
        user_name = self._coordinator.user_display_name(self._user_id)
        return f"Muskelgruppen-Fortschritt · {user_name}"

    @property
    def native_value(self) -> int:
        """Anzahl der Muskelgruppen, für die dieser User Daten hat."""
        return len(self._coordinator.get_user_muscle_progress(self._user_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Vollständiges Bundle + Kontext für Cards/Automationen."""
        bundle = self._coordinator.get_user_muscle_progress(self._user_id)
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "is_muscle_progress": True,
            "group_count": len(bundle),
            "bodyweight_kg": self._coordinator.get_user_bodyweight(self._user_id),
            "window_days": DEFAULT_WINDOW_DAYS,
            "min_trend_days": DEFAULT_MIN_TREND_DAYS,
            "min_trend_span_days": DEFAULT_MIN_TREND_SPAN_DAYS,
            "muscle_groups": bundle,
        }


def _build_per_user_muscle_progress_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build the single muscle-progress overview sensor for one user (Phase 3c)."""
    return [HAFitnessUserMuscleProgressSensor(coordinator, entry, user)]


class HAFitnessUserMuscleActivitySensor(_HAFitnessSensorBase):
    """Muscle Body Map: periodische Aktivitaet pro Muskelgruppe (Lucas 22.12.).

    State = Anzahl Gruppen mit Daten im Default-Zeitraum (28 d).
    Das Bundle (alle 4 Zeitraeume) liegt in den Attributen unter
    ``muscle_activity`` mit Flag ``is_muscle_activity`` fuer Card-Discovery.
    Ehrlich: Gruppen ohne Daten erscheinen mit Null-Werten (enabled-Gruppen),
    keine Vermischung mit „nicht trainiert" ohne Historie.
    """

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
    ) -> None:
        super().__init__(coordinator, entry)
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_muscle_activity"
        )
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Muskelaktivitaet + owning user (per-user entities)."""
        user_name = self._coordinator.user_display_name(self._user_id)
        return f"Muskelaktivität · {user_name}"

    @property
    def native_value(self) -> int:
        """Anzahl Gruppen mit Daten im Default-Zeitraum (28 d)."""
        bundle = self._coordinator.get_user_muscle_activity(self._user_id)
        period = MUSCLE_ACTIVITY_DEFAULT_PERIOD
        return sum(
            1
            for group in bundle.values()
            if isinstance(group, dict)
            and (group.get("periods") or {}).get(period, {}).get("sets", 0) > 0
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Vollstaendiges Bundle + Kontext fuer Cards/Automationen."""
        bundle = self._coordinator.get_user_muscle_activity(self._user_id)
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "is_muscle_activity": True,
            "default_period": MUSCLE_ACTIVITY_DEFAULT_PERIOD,
            "muscle_activity": bundle,
        }


def _build_per_user_muscle_activity_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build the single muscle-activity overview sensor for one user."""
    return [HAFitnessUserMuscleActivitySensor(coordinator, entry, user)]


class HAFitnessLoadSensor(_HAFitnessSensorBase):
    """H3: Belastungssteuerung (ACWR) fuer einen User-Lane.

    State = Acute:Chronic-Workload-Ratio (7-Tage- vs. 28-Tage-
    Tagesdurchschnitt der Volumenlast). Ohne ausreichende Datenlage
    (weniger als 4 Trainingstage im 28-Tage-Fenster) zeigt der Sensor
    ehrlich ``unknown`` statt einer geratenen Zahl. Attribute tragen
    Zone, Volumenlast, Wochen-Sätze pro Muskelgruppe gegen die
    Schoenfeld-Landmarks (10-20 primäre Sätze/Woche) und das
    Deload-Flag.
    """

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
    ) -> None:
        super().__init__(coordinator, entry)
        self._coordinator = coordinator
        self._entry = entry
        self._user_id = user["id"]
        self._attr_unique_id = f"{entry.entry_id}_user_{self._user_id}_load_status"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Belastungssteuerung + owning user (per-user entities)."""
        user_name = self._coordinator.user_display_name(self._user_id)
        return f"Belastungssteuerung · {user_name}"

    @property
    def native_value(self) -> float | None:
        """ACWR, oder None (unknown) bei unzureichender Datenlage."""
        bundle = self._coordinator.get_user_load_status(self._user_id)
        if bundle.get("status") != "ok":
            return None
        value = bundle.get("acwr")
        return float(value) if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Vollständiges Bundle + Kontext für Cards/Automationen."""
        bundle = self._coordinator.get_user_load_status(self._user_id)
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "is_load_status": True,
            "status": bundle.get("status", "insufficient_data"),
            "zone": bundle.get("zone"),
            "acute_avg": bundle.get("acute_avg"),
            "chronic_avg": bundle.get("chronic_avg"),
            "acute_total": bundle.get("acute_total"),
            "chronic_total": bundle.get("chronic_total"),
            "days_with_data": bundle.get("days_with_data"),
            "weekly_primary_sets": bundle.get("weekly_primary_sets", {}),
            "landmark_status": bundle.get("landmark_status", {}),
            "landmark_low_groups": bundle.get("landmark_low_groups", []),
            "deload_suggested": bundle.get("deload_suggested", False),
            "acute_days": bundle.get("acute_days", 7),
            "chronic_days": bundle.get("chronic_days", 28),
        }


def _build_per_user_load_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build the single load-management (ACWR) sensor for one user (H3)."""
    return [HAFitnessLoadSensor(coordinator, entry, user)]


def _build_per_user_strength_level_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build one strength-level sensor per classifiable pattern (Phase 3a).

    Only the three big lifts with published norms (squat/bench_press/
    deadlift) and only when enabled in the exercise catalog. Sensors exist
    even without a profile yet (state ``unknown``) so automations can rely
    on stable entity ids.
    """
    patterns = [
        pattern
        for pattern in sorted(CLASSIFIABLE_PATTERNS)
        if pattern in coordinator.enabled_exercise_ids
    ]
    return [
        HAFitnessUserStrengthLevelSensor(coordinator, entry, user, pattern)
        for pattern in patterns
    ]


def _build_per_user_body_metric_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build one body-metric sensor per configured metric for one user."""
    return [
        HAFitnessBodyMetricSensor(coordinator, entry, user, metric_key)
        for metric_key in _BODY_METRIC_SPECS
    ]


_PER_USER_METRICS = {
    "total_volume": {
        "translation_key": "user_total_volume",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "unit": UnitOfMass.KILOGRAMS,
        "getter": lambda s: s.get("total_volume", 0.0),
    },
    "total_sets": {
        "translation_key": "user_total_sets",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "unit": None,
        "getter": lambda s: s.get("total_sets", 0),
    },
    "workout_count": {
        "translation_key": "user_workout_count",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "unit": None,
        "getter": lambda s: s.get("workout_count", 0),
    },
    "weekly_volume": {
        "translation_key": "user_weekly_volume",
        "state_class": SensorStateClass.TOTAL,
        "unit": UnitOfMass.KILOGRAMS,
        "getter": lambda s: s.get("weekly_volume", 0.0),
    },
    "weekly_sets": {
        "translation_key": "user_weekly_sets",
        "state_class": SensorStateClass.TOTAL,
        "unit": None,
        "getter": lambda s: s.get("weekly_sets", 0),
    },
}


class HAFitnessPerUserSensor(_HAFitnessSensorBase):
    """Sensor for a single training metric of one HA user."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        metric_key: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._user_id = user["id"]
        self._user_name = user.get("display_name") or user.get("name") or self._user_id
        self._metric_key = metric_key
        self._attr_translation_key = _PER_USER_METRICS[metric_key]["translation_key"]
        self._attr_state_class = _PER_USER_METRICS[metric_key]["state_class"]
        unit = _PER_USER_METRICS[metric_key]["unit"]
        if unit:
            self._attr_native_unit_of_measurement = unit
        self._attr_unique_id = f"{entry.entry_id}_user_{self._user_id}_{metric_key}"

    @property
    def _user_stats(self) -> dict[str, Any]:
        """Read per-user stats synchronously from the coordinator cache."""
        return self._coordinator._user_statistics.get(self._user_id, {
            "total_volume": 0.0,
            "total_sets": 0,
            "workout_count": 0,
            "weekly_volume": 0.0,
            "weekly_sets": 0,
        })

    @property
    def native_value(self) -> float | int | None:
        stats = self._user_stats
        getter = _PER_USER_METRICS[self._metric_key]["getter"]
        return getter(stats)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        stats = self._user_stats
        attrs: dict[str, Any] = {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
        }
        if self._metric_key in ("total_volume", "weekly_volume"):
            attrs["weekly_volume"] = stats.get("weekly_volume")
        if self._metric_key in ("total_sets", "weekly_sets"):
            attrs["weekly_sets"] = stats.get("weekly_sets")
        return attrs



def _build_per_user_entities(
    coordinator: HAFitnessCoordinator, entry: ConfigEntry, user: dict[str, Any]
) -> list[SensorEntity]:
    """Build all per-user sensors for one HA user."""
    return [
        HAFitnessPerUserSensor(coordinator, entry, user, metric_key)
        for metric_key in _PER_USER_METRICS
    ] + [
        HAFitnessCoachingLevelSensor(coordinator, entry, user),
        HAFitnessCoachingSuggestionSensor(coordinator, entry, user),
    ]


# ---------------------------------------------------------------------------
# Coaching data-quality sensor: one per human user (level 1-3)
# ---------------------------------------------------------------------------

_DATA_QUALITY_LEVEL_LABELS = {
    1: "Level 1 — keine Datenlage (blinde Vorschläge)",
    2: "Level 2 — gute Datenlage (datenbasierte Vorschläge)",
    3: "Level 3 — lange Datenlage + Muster (Stärken/Schwächen)",
}


class HAFitnessCoachingLevelSensor(_HAFitnessSensorBase):
    """Coaching data-basis maturity (level 1-3) for one human user.

    Level is a per-client (global) property computed from the user's whole
    training history: weeks span, distinct training days, total sets and the
    regularity of session gaps (strength.data_quality_level). It answers
    "wie belastbar sind Coaching-Vorschläge für diesen Clienten?".
    """

    _attr_translation_key = "user_coaching_level"

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
    ) -> None:
        super().__init__(coordinator, entry)
        self._user_id = user["id"]
        self._attr_unique_id = f"{entry.entry_id}_user_{self._user_id}_coaching_level"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Append the owning user so per-user entities are distinguishable in lists."""
        base = super().name or ""
        return f"{base} · {self._coordinator.user_display_name(self._user_id)}"

    @property
    def native_value(self) -> int:
        """Return the coaching data-basis level (1, 2 or 3)."""
        return int(self._coordinator.get_user_data_quality(self._user_id).get("level", 1))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        dq = self._coordinator.get_user_data_quality(self._user_id)
        level = int(dq.get("level", 1))
        cv = dq.get("regularity_cv")
        projections = self._coordinator.get_user_projections(self._user_id)
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "level_label": _DATA_QUALITY_LEVEL_LABELS.get(level, ""),
            "total_sets": dq.get("total_sets", 0),
            "distinct_training_days": dq.get("distinct_days", 0),
            "weeks_span": round(float(dq.get("weeks_span") or 0.0), 1),
            "regularity_cv": round(float(cv), 2) if cv is not None else None,
            "thresholds": {
                "level_2": {
                    "weeks": DATA_QUALITY_L2["weeks"],
                    "days": DATA_QUALITY_L2["days"],
                    "sets": DATA_QUALITY_L2["sets"],
                },
                "level_3": {
                    "weeks": DATA_QUALITY_L3["weeks"],
                    "days": DATA_QUALITY_L3["days"],
                    "sets": DATA_QUALITY_L3["sets"],
                },
            },
            # Phase 2c: "noch X Trainings bis Level 2/3"-Projektion.
            "projection": projections.get("data_basis"),
        }


# ---------------------------------------------------------------------------
# Coaching suggestion sensor (Phase 2b): one per human user
# ---------------------------------------------------------------------------

class HAFitnessCoachingSuggestionSensor(_HAFitnessSensorBase):
    """Coaching-Vorschläge pro menschlichem User (Phase 2b, Regel-Engine).

    State = Anzahl aktiver Vorschläge (0 = gerade nichts). Die Vorschläge
    selbst liegen als Attribute vor (stabile IDs, an die Automationen
    ankoppeln können). Engine: coaching.generate_coaching_suggestions
    (Pure Function — Regeln + Level-Gating siehe coaching.py).
    """

    _attr_translation_key = "user_coaching_suggestions"

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
    ) -> None:
        super().__init__(coordinator, entry)
        self._user_id = user["id"]
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_coaching_suggestions"
        )
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Append the owning user so per-user entities are distinguishable in lists."""
        base = super().name or ""
        return f"{base} · {self._coordinator.user_display_name(self._user_id)}"

    @property
    def native_value(self) -> int:
        """Return the number of active coaching suggestions."""
        return len(self._coordinator.get_user_coaching_suggestions(self._user_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        coaching = self._coordinator.get_user_coaching(self._user_id)
        dq = self._coordinator.get_user_data_quality(self._user_id)
        level = int(dq.get("level", 1))
        suggestions = coaching.get("suggestions", [])
        return {
            "user_id": self._user_id,
            "user_name": self._coordinator.user_display_name(self._user_id),
            "level": level,
            "level_label": _DATA_QUALITY_LEVEL_LABELS.get(level, ""),
            "suggestion_count": len(suggestions),
            "suggestions": suggestions,
            "generated_at": coaching.get("generated_at"),
        }


# ---------------------------------------------------------------------------
# Per-user exercise sensors: one entity set per user per exercise
# ---------------------------------------------------------------------------

class HAFitnessPerUserExerciseSensor(_HAFitnessSensorBase):
    """Sensor for a single exercise metric of one HA user."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        exercise_id: str,
        field: str,
        translation_key: str,
        unit: str | None = None,
    ) -> None:
        super().__init__(coordinator, entry)
        self._user_id = user["id"]
        self._exercise_id = exercise_id
        self._field = field
        self._exercise_key = _exercise_key(exercise_id)
        self._attr_translation_key = translation_key
        if unit:
            self._attr_native_unit_of_measurement = unit
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_"
            f"exercise_{self._exercise_key}_{field}"
        )

    @property
    def _stats(self) -> dict[str, Any]:
        user_stats = self._coordinator._exercise_metric_stats_per_user.get(
            self._user_id, {}
        )
        return user_stats.get(self._exercise_id, {})

    @property
    def native_value(self) -> float | int | None:
        value = self._stats.get(self._field)
        if value is None:
            return None
        return float(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "user_id": self._user_id,
            "exercise_id": self._exercise_id,
            "exercise_key": self._exercise_key,
            "exercise_name": self._coordinator.exercise_display_name(
                self._exercise_id
            ),
            "field": self._field,
        }


def _build_per_user_exercise_entities(
    coordinator: HAFitnessCoordinator,
    entry: ConfigEntry,
    user: dict[str, Any],
    exercise_id: str,
) -> list[SensorEntity]:
    """Build all per-user exercise sensors for one user + one exercise."""
    metric_type = coordinator.exercise_metric_type(exercise_id)
    exercise_key = _exercise_key(exercise_id)
    base = f"{entry.entry_id}_user_{user['id']}"

    if metric_type == METRIC_TYPE_STRENGTH:
        return [
            HAFitnessPerUserExerciseSensor(
                coordinator, entry, user, exercise_id,
                field="total_volume",
                translation_key="user_exercise_total_volume",
                unit=UnitOfMass.KILOGRAMS,
            ),
            HAFitnessPerUserExerciseSensor(
                coordinator, entry, user, exercise_id,
                field="total_sets",
                translation_key="user_exercise_total_sets",
                unit="count",
            ),
            HAFitnessPerUserExerciseSensor(
                coordinator, entry, user, exercise_id,
                field="pr_weight",
                translation_key="user_exercise_pr",
                unit=UnitOfMass.KILOGRAMS,
            ),
            HAFitnessPerUserExerciseSensor(
                coordinator, entry, user, exercise_id,
                field="estimated_1rm",
                translation_key="user_exercise_estimated_1rm",
                unit=UnitOfMass.KILOGRAMS,
            ),
        ]

    if metric_type == METRIC_TYPE_BODYWEIGHT:
        return [
            HAFitnessPerUserExerciseSensor(
                coordinator, entry, user, exercise_id,
                field="total_reps",
                translation_key="user_exercise_total_reps",
                unit="count",
            ),
        ]

    # CARDIO / DURATION / DISTANCE / HOLD
    return [
        HAFitnessPerUserExerciseSensor(
            coordinator, entry, user, exercise_id,
            field="total_duration",
            translation_key="user_exercise_total_duration",
            unit=UnitOfTime.MINUTES,
        ),
    ]


class HAFitnessPerUserEquipmentSensor(_HAFitnessSensorBase):
    """Sensor for a single equipment metric of one HA user."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        equipment_id: str,
        field: str,
        translation_key: str,
        unit: str | None = None,
    ) -> None:
        super().__init__(coordinator, entry)
        self._user_id = user["id"]
        self._equipment_id = equipment_id
        self._field = field
        self._attr_translation_key = translation_key
        if unit:
            self._attr_native_unit_of_measurement = unit
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_"
            f"equipment_{equipment_id}_{field}"
        )

    @property
    def _stats(self) -> dict[str, Any]:
        user_stats = self._coordinator._equipment_stats_per_user.get(
            self._user_id, {}
        )
        return user_stats.get(self._equipment_id, {})

    @property
    def native_value(self) -> float | int | None:
        value = self._stats.get(self._field)
        if value is None:
            return None
        return float(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "user_id": self._user_id,
            "equipment_id": self._equipment_id,
        }
        name = self._coordinator.equipment_display_name(
            self._equipment_id
        )
        if name:
            attrs["equipment_name"] = name
        return attrs


def _build_per_user_equipment_entities(
    coordinator: HAFitnessCoordinator,
    entry: ConfigEntry,
    user: dict[str, Any],
    equipment_id: str,
) -> list[SensorEntity]:
    """Build per-user equipment sensors for one user + one equipment."""
    return [
        HAFitnessPerUserEquipmentSensor(
            coordinator, entry, user, equipment_id,
            field="total_volume",
            translation_key="user_equipment_total_volume",
            unit=UnitOfMass.KILOGRAMS,
        ),
        HAFitnessPerUserEquipmentSensor(
            coordinator, entry, user, equipment_id,
            field="total_sets",
            translation_key="user_equipment_total_sets",
            unit="count",
        ),
        HAFitnessPerUserEquipmentSensor(
            coordinator, entry, user, equipment_id,
            field="total_trainings",
            translation_key="user_equipment_total_trainings",
            unit="count",
        ),
    ]


class HAFitnessPerUserMuscleGroupSensor(_HAFitnessSensorBase):
    """Sensor for a single muscle-group metric of one HA user."""

    def __init__(
        self,
        coordinator: HAFitnessCoordinator,
        entry: ConfigEntry,
        user: dict[str, Any],
        muscle_group_id: str,
        field: str,
        translation_key: str,
        unit: str | None = None,
    ) -> None:
        super().__init__(coordinator, entry)
        self._user_id = user["id"]
        self._muscle_group_id = muscle_group_id
        self._field = field
        self._attr_translation_key = translation_key
        if unit:
            self._attr_native_unit_of_measurement = unit
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        self._attr_unique_id = (
            f"{entry.entry_id}_user_{self._user_id}_"
            f"muscle_{muscle_group_id}_{field}"
        )

    @property
    def _stats(self) -> dict[str, Any]:
        user_stats = self._coordinator._muscle_stats_per_user.get(
            self._user_id, {}
        )
        return user_stats.get(self._muscle_group_id, {})

    @property
    def native_value(self) -> float | int | None:
        value = self._stats.get(self._field)
        if value is None:
            return None
        return float(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "user_id": self._user_id,
            "muscle_group_id": self._muscle_group_id,
        }
        name = self._coordinator.muscle_group_display_name(
            self._muscle_group_id
        )
        if name:
            attrs["muscle_group_name"] = name
        return attrs


def _build_per_user_muscle_group_entities(
    coordinator: HAFitnessCoordinator,
    entry: ConfigEntry,
    user: dict[str, Any],
    muscle_group_id: str,
) -> list[SensorEntity]:
    """Build per-user muscle-group sensors for one user + one muscle group."""
    return [
        HAFitnessPerUserMuscleGroupSensor(
            coordinator, entry, user, muscle_group_id,
            field="total_volume",
            translation_key="user_muscle_total_volume",
            unit=UnitOfMass.KILOGRAMS,
        ),
        HAFitnessPerUserMuscleGroupSensor(
            coordinator, entry, user, muscle_group_id,
            field="total_sets",
            translation_key="user_muscle_total_sets",
            unit="count",
        ),
    ]
