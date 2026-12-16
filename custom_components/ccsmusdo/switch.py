from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import OutputInfo, PanelSnapshot, ZoneInfo
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator

OUTPUT_FUNCTION_LABELS: dict[int, str] = {
    0: "No Function",
    1: "Strobe",
    2: "Siren",
    4: "Follow Entry / Exit Delay",
    5: "Follow Entry Delay",
    6: "Follow Exit Delay",
    8: "Follow Function Key",
    9: "System Trouble",
    13: "Zone Alarm (DEOL)",
    14: "Zone Fault (DEOL)",
    15: "Zone Tamper (DEOL)",
    16: "Zone Follow",
    17: "Buzzer Follow",
    18: "Armed Away",
    19: "Time Schedule Active",
    22: "Armed Stay",
    23: "Fire Alarm",
    25: "Fire And Alarm",
    32: "Permanent On",
    33: "Armed Stay / Away",
    34: "Lighting Control",
}


def _has_bit(value: int | None, bit: int) -> bool:
    if value is None:
        return False
    return bool(value & (1 << bit))


def _is_zone_bypassed(zone: ZoneInfo | None) -> bool:
    if zone is None:
        return False
    if zone.bypass in ("1", "true", "True"):
        return True
    if zone.bypass in ("0", "false", "False"):
        return False
    return False


def _icon_for_output(output: OutputInfo | None, is_on: bool) -> str:
    if output is not None:
        if output.function == 1:
            return "mdi:alarm-light" if is_on else "mdi:alarm-light-outline"
        if output.function == 2:
            return "mdi:bullhorn" if is_on else "mdi:bullhorn-outline"
        if output.function == 34:
            return "mdi:lightbulb" if is_on else "mdi:lightbulb-outline"
    return "mdi:electric-switch-closed" if is_on else "mdi:electric-switch"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SwitchEntity] = [
        CCSMuSDOConnectionSwitch(coordinator, entry)
    ]

    snapshot: PanelSnapshot | None = coordinator.data
    if snapshot:
        for zone_id in sorted(
            snapshot.zones.keys(),
            key=lambda item: int(item) if item.isdigit() else 999999,
        ):
            entities.append(CCSMuSDOZoneBypassSwitch(coordinator, entry, zone_id))

        for output_id in sorted(
            snapshot.outputs.keys(),
            key=lambda item: int(item) if item.isdigit() else 999999,
        ):
            entities.append(CCSMuSDOOutputSwitch(coordinator, entry, output_id))

    async_add_entities(entities)


class CCSMuSDOConnectionSwitch(
    CoordinatorEntity[CCSMuSDODataCoordinator], SwitchEntity
):
    """Switch om de TCP-verbinding met het ccsMuSDO-paneel te openen of te sluiten."""

    _attr_has_entity_name = True
    _attr_name = "Verbinding"
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:lan-connect"

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_connection_switch"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        """De verbindingsschakelaar blijft altijd beschikbaar zodat je weer kunt verbinden."""
        return True

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.connection_enabled)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "socket_connected": self.coordinator.client.is_connected,
            "host": self.coordinator.client.host,
            "port": self.coordinator.client.port,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_connection_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_connection_enabled(False)


class CCSMuSDOZoneBypassSwitch(
    CoordinatorEntity[CCSMuSDODataCoordinator], SwitchEntity
):
    """Switch om een zone op het ccsMuSDO-paneel te overbruggen (bypass)."""

    _attr_has_entity_name = True
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        zone_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._zone_id = zone_id
        self._attr_unique_id = f"{entry.entry_id}_zone_bypass_{zone_id}"

        zone = self._zone
        base_name = zone.name if zone else f"Zone {zone_id}"
        self._attr_name = f"{base_name} bypass"
        self._attr_device_info = coordinator.device_info

    @property
    def _zone(self) -> ZoneInfo | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.zones.get(self._zone_id)

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.last_update_success
            and self.coordinator.data is not None
            and self._zone is not None
        )

    @property
    def is_on(self) -> bool:
        return _is_zone_bypassed(self._zone)

    @property
    def icon(self) -> str:
        return "mdi:shield-off" if self.is_on else "mdi:shield-check"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        zone = self._zone
        if zone is None:
            return {}
        return {
            "zone_id": zone.zone_id,
            "bypass_raw": zone.bypass,
            "raw_curr_state": zone.curr_state,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_zone_bypass(self._zone_id, 1)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_zone_bypass(self._zone_id, 0)


class CCSMuSDOOutputSwitch(
    CoordinatorEntity[CCSMuSDODataCoordinator], SwitchEntity
):
    """Schakelaar voor een programmeerbare output van het ccsMuSDO-paneel."""

    _attr_has_entity_name = True
    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        output_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._output_id = output_id
        self._attr_unique_id = f"{entry.entry_id}_output_{output_id}"

        output = self._output
        self._attr_name = output.name if output else f"Output {output_id}"
        self._attr_device_info = coordinator.device_info

    @property
    def _output(self) -> OutputInfo | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.outputs.get(self._output_id)

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.last_update_success
            and self.coordinator.data is not None
            and self._output is not None
        )

    @property
    def is_on(self) -> bool:
        output = self._output
        if output is None or output.curr_state is None:
            return False
        return output.curr_state > 0

    @property
    def icon(self) -> str:
        return _icon_for_output(self._output, self.is_on)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        output = self._output
        if output is None:
            return {}

        return {
            "output_id": output.output_id,
            "output_type": output.output_type,
            "raw_curr_state": output.curr_state,
            "function": output.function,
            "function_label": (
                OUTPUT_FUNCTION_LABELS.get(output.function, f"unknown_{output.function}")
                if output.function is not None
                else None
            ),
            "time": output.time,
            "options": output.options,
            "inverted": _has_bit(output.options, 0),
            "allow_manual": _has_bit(output.options, 4),
            "device_id": output.device_id,
            "terminal_nr": output.terminal_nr,
            "areas": output.areas,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_output_state(self._output_id, 2)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_output_state(self._output_id, 0)