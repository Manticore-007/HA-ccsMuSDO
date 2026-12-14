from __future__ import annotations

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import AreaInfo, PanelSnapshot
from .const import DOMAIN
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator


def _has_bit(value: int, bit: int) -> bool:
    return bool(value & (1 << bit))


def _map_area_state(area: AreaInfo) -> AlarmControlPanelState | None:
    """
    Vertaalt area CURR_STATE naar Home Assistant AlarmControlPanelState,
    in lijn met AreasScreenComponent (1 = disarmed, 4 = exiting/arming, 129 = triggered, overig = armed).
    """
    state = area.curr_state
    if state is None:
        return None

    if state == 1:
        return AlarmControlPanelState.DISARMED
    if state == 4:
        return AlarmControlPanelState.ARMING
    if state == 129:
        return AlarmControlPanelState.TRIGGERED

    if _has_bit(state, 6) or state == 66:
        return AlarmControlPanelState.ARMED_HOME
    return AlarmControlPanelState.ARMED_AWAY


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    snapshot: PanelSnapshot | None = coordinator.data
    if not snapshot:
        return

    entities = [
        CCSMuSDOAreaAlarmPanel(coordinator, entry, area_id)
        for area_id in sorted(
            snapshot.areas.keys(),
            key=lambda item: int(item) if item.isdigit() else 999999,
        )
    ]
    async_add_entities(entities)


class CCSMuSDOAreaAlarmPanel(
    CoordinatorEntity[CCSMuSDODataCoordinator], AlarmControlPanelEntity
):
    """Alarm control panel voor een area op het ccsMuSDO-paneel."""

    _attr_has_entity_name = True
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = False
    _attr_supported_features = (
        AlarmControlPanelEntityFeature.ARM_HOME
        | AlarmControlPanelEntityFeature.ARM_AWAY
    )

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        area_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._area_id = area_id
        self._attr_unique_id = f"{entry.entry_id}_area_{area_id}"

        area = self._area
        self._attr_name = area.name if area else f"Area {area_id}"

        host = entry.data.get(CONF_HOST, entry.entry_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ASB ccsMuSDO ({host})",
            manufacturer="ASB Security",
            model="ccsMuSDO CCS7100",
        )

    @property
    def _area(self) -> AreaInfo | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.areas.get(self._area_id)

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.last_update_success
            and self.coordinator.data is not None
        )

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        area = self._area
        if area is None:
            return None
        return _map_area_state(area)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        area = self._area
        if area is None:
            return {}
        return {
            "area_id": area.area_id,
            "raw_curr_state": area.curr_state,
            "open_zones": area.open_zones,
            "open_zones_count": len(area.open_zones),
            "troubles": area.troubles,
            "troubles_count": len(area.troubles),
            "has_open_zones_or_troubles": bool(area.open_zones or area.troubles),
            "last_error": self.coordinator.last_area_error.get(self._area_id),
        }

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self.coordinator.async_set_area_state(self._area_id, 1)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self.coordinator.async_set_area_state(self._area_id, 2)

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        await self.coordinator.async_set_area_state(self._area_id, 66)