from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PIN, CONF_PORT, Platform
from homeassistant.core import HomeAssistant

from .client import CCSMuSDOClient
from .const import (
    CONF_DEVICE_KEY,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
)
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> bool:
    """Zet ASB Security ccsMuSDO op vanuit een config entry."""
    client = CCSMuSDOClient(
        host=entry.data[CONF_HOST],
        pincode=entry.data[CONF_PIN],
        device_key=entry.data[CONF_DEVICE_KEY],
        port=entry.data.get(CONF_PORT, DEFAULT_PORT),
    )

    coordinator = CCSMuSDODataCoordinator(
        hass=hass,
        client=client,
        entry=entry,
        scan_interval=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
    )

    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> bool:
    """Verwijder platforms en sluit de TCP-verbinding netjes af."""
    unload_ok = await hass.config_entries.unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.client.close()
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> None:
    """Herlaad de integratie bij gewijzigde opties."""
    await hass.config_entries.async_reload(entry.entry_id)
