"""Select platform for switching between XML polling and VirtualKeypad."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator

OPTION_XML = "xml"
OPTION_KEYPAD = "keypad"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ccsMuSDO session mode select entity."""
    coordinator = entry.runtime_data
    async_add_entities([CCSMuSDOSessionModeSelect(coordinator, entry)])


class CCSMuSDOSessionModeSelect(
    CoordinatorEntity[CCSMuSDODataCoordinator], SelectEntity
):
    """Exclusive session selector between XML client and virtual keypad."""

    _attr_has_entity_name = True
    _attr_translation_key = "session_mode"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:swap-horizontal"
    _attr_options = [OPTION_XML, OPTION_KEYPAD]

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_session_mode"
        self._attr_device_info = coordinator.device_info

    @property
    def current_option(self) -> str:
        if self.coordinator.keypad is not None and self.coordinator.keypad.is_connected:
            return OPTION_KEYPAD
        if self.coordinator.session_mode == OPTION_KEYPAD:
            return OPTION_KEYPAD
        return OPTION_XML

    async def async_select_option(self, option: str) -> None:
        if option not in self._attr_options:
            raise HomeAssistantError(f"Ongeldige sessiemodus: {option}")
        try:
            await self.coordinator.async_set_session_mode(option)
        except Exception as err:
            raise HomeAssistantError(
                f"Kon niet wisselen naar modus '{option}': {err}"
            ) from err