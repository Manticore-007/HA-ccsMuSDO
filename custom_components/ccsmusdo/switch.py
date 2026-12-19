from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import OutputInfo, PanelSnapshot, ZoneInfo
from .coordinator import (
    CCSMuSDOConfigEntry,
    CCSMuSDODataCoordinator,
    is_zone_bypassed,
)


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

        sorted_outputs = sorted(
            snapshot.outputs.values(),
            key=lambda out: int(out.output_id) if out.output_id.isdigit() else 999999,
        )
        for output in sorted_outputs:
            if output.allow_manual and not output.is_dimmer:
                entities.append(
                    CCSMuSDOOutputSwitch(coordinator, entry, output.output_id)
                )

    async_add_entities(entities)


class CCSMuSDOConnectionSwitch(
    CoordinatorEntity[CCSMuSDODataCoordinator], SwitchEntity
):
    """Switch om de TCP-verbinding met het ccsMuSDO-paneel te openen of te sluiten."""

    _attr_has_entity_name = True
    _attr_translation_key = "connection"
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_entity_category = EntityCategory.CONFIG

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
    def icon(self) -> str:
        return (
            "mdi:lan-connect"
            if self.coordinator.client.is_connected
            else "mdi:lan-disconnect"
        )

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
        return is_zone_bypassed(self._zone)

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
    """Switch voor handmatig bedienbare systeem- en X10-relaisuitgangen."""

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
        self._attr_unique_id = f"{entry.entry_id}_output_switch_{output_id}"
        self._attr_device_info = coordinator.device_info

        output = self._output
        self._attr_name = output.name if output else f"Output {output_id}"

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
            and self._output is not None
        )

    @property
    def is_on(self) -> bool:
        output = self._output
        if output is None:
            return False
        if output.is_x10:
            return output.x10_dim_value > 0 or output.curr_state == 1
        return output.curr_state == 1

    @property
    def icon(self) -> str:
        return "mdi:toggle-switch" if self.is_on else "mdi:toggle-switch-off-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        output = self._output
        if output is None:
            return {}
        return {
            "output_id": output.output_id,
            "output_type": output.output_type,
            "curr_state": output.curr_state,
            "function": output.output_function,
            "is_x10": output.is_x10,
            "x10_house_code": output.x10_house_code if output.is_x10 else None,
            "x10_device_code": output.x10_device_code if output.is_x10 else None,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        output = self._output
        if output is not None and output.is_x10:
            await self.coordinator.async_set_output_state(
                self._output_id, x10_dim_value=1
            )
        else:
            await self.coordinator.async_set_output_state(
                self._output_id, curr_state=1
            )

    async def async_turn_off(self, **kwargs: Any) -> None:
        output = self._output
        if output is not None and output.is_x10:
            await self.coordinator.async_set_output_state(
                self._output_id, x10_dim_value=0
            )
        else:
            await self.coordinator.async_set_output_state(
                self._output_id, curr_state=0
            )
