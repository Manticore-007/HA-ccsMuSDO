from __future__ import annotations

from typing import Any

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator

# NEW_STATE waarden bevestigd uit ArmingScreenComponent.as
NEW_STATE_DISARM = 1
NEW_STATE_ARM_AWAY = 2
NEW_STATE_ARM_STAY = 66

SYSTEM_STATE_TO_HA_STATE: dict[str, AlarmControlPanelState] = {
    "systemIsInAlarm": AlarmControlPanelState.TRIGGERED,
    "systemIsInEntryDelay": AlarmControlPanelState.PENDING,
    "systemIsExitDelay": AlarmControlPanelState.ARMING,
    "systemIsInExitDelay": AlarmControlPanelState.ARMING,
    "systemIsAutoArming": AlarmControlPanelState.ARMING,
    "systemIsStayArmed": AlarmControlPanelState.ARMED_HOME,
    "systemIsFullyArmed": AlarmControlPanelState.ARMED_AWAY,
    "systemIsNoEntryArmed": AlarmControlPanelState.ARMED_NIGHT,
    "systemIsPartiallyArmed": AlarmControlPanelState.ARMED_HOME,
    "systemIsPartiallyArmedTroubles": AlarmControlPanelState.ARMED_HOME,
    "systemIsReadyToArm": AlarmControlPanelState.DISARMED,
    "systemIsReadyToArmTroubles": AlarmControlPanelState.DISARMED,
    "systemIsNotReadyToArm": AlarmControlPanelState.DISARMED,
    "systemIsInWalkTest": AlarmControlPanelState.DISARMED,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Zet de ASB ccsMuSDO alarm_control_panel op vanuit een config entry."""
    coordinator = entry.runtime_data
    async_add_entities([CCSMuSDOAlarmControlPanel(coordinator, entry)])


class CCSMuSDOAlarmControlPanel(
    CoordinatorEntity[CCSMuSDODataCoordinator], AlarmControlPanelEntity
):
    """Alarm Control Panel voor het ASB Security ccsMuSDO-paneel."""

    _attr_has_entity_name = True
    _attr_name = "Alarm"
    _attr_code_arm_required = False
    _attr_code_disarm_required = False
    _attr_supported_features = (
        AlarmControlPanelEntityFeature.ARM_HOME
        | AlarmControlPanelEntityFeature.ARM_AWAY
    )

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_alarm_control_panel"
        host = entry.data.get(CONF_HOST, entry.entry_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ASB ccsMuSDO ({host})",
            manufacturer="ASB Security",
            model="ccsMuSDO CCS7100",
        )

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.data is not None
            and bool(self.coordinator.data.areas)
        )

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        if not self.coordinator.data or not self.coordinator.data.areas:
            return None
        return SYSTEM_STATE_TO_HA_STATE.get(self.coordinator.system_state)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {}
        open_zones = self.coordinator.open_zones_list
        troubles = self.coordinator.troubles_list
        return {
            "system_state": self.coordinator.system_state,
            "ready_to_arm": self.coordinator.ready_to_arm,
            "has_troubles": self.coordinator.has_troubles,
            "troubles_count": len(troubles),
            "troubles": troubles,
            "open_zones_count": len(open_zones),
            "open_zones": open_zones,
            "areas": self.coordinator.areas_summary_list,
        }

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self.coordinator.async_set_all_areas_state(NEW_STATE_DISARM)

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        await self.coordinator.async_set_all_areas_state(NEW_STATE_ARM_STAY)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self.coordinator.async_set_all_areas_state(NEW_STATE_ARM_AWAY)