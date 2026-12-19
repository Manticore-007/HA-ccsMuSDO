from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CCSMuSDODataCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ccsMuSDO button entities."""
    coordinator: CCSMuSDODataCoordinator = entry.runtime_data
    async_add_entities([CCSMuSDOSyncTimeButton(coordinator, entry)])


class CCSMuSDOSyncTimeButton(ButtonEntity):
    """Button to sync the ccsMuSDO panel clock with Home Assistant."""

    _attr_has_entity_name = True
    _attr_translation_key = "sync_time"
    _attr_icon = "mdi:clock-sync"

    def __init__(
        self, coordinator: CCSMuSDODataCoordinator, entry: ConfigEntry
    ) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_sync_time"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        """Handle the button press."""
        await self._coordinator.async_sync_time()
