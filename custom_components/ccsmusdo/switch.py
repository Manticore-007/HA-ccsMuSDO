from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import PanelSnapshot, ZoneInfo
from .const import DOMAIN
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator


def _is_zone_bypassed(zone: ZoneInfo | None) -> bool:
    if zone is None:
        return False
    if zone.bypass in ("1", "true", "True"):
        return True
    if zone.bypass in ("0", "false", "False"):
        return False
    return False


def _panel_device_info(entry: CCSMuSDOConfigEntry) -> DeviceInfo:
    host = entry.data.get(CONF_HOST, entry.entry_id)
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"ASB ccsMuSDO ({host})",
        manufacturer="ASB Security",
        model="ccsMuSDO CCS7100",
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
        self._attr_device_info = _panel_device_info(entry)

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
        self._attr_device_info = _panel_device_info(entry)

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