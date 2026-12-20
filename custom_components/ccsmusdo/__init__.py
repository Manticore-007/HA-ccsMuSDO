"""Home Assistant integration setup for HA-ccsMuSDO."""

from __future__ import annotations
from pathlib import Path

import logging

import voluptuous as vol

from homeassistant.const import CONF_HOST, CONF_PIN, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.network import get_url
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig

from .keypad import KNOWN_KEYS, VirtualKeypad
from .client import CCSMuSDOClient
from .const import (
    CONF_DEVICE_KEY,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
]

SERVICE_SEND_KEY = "send_key"
ATTR_KEY = "key"
ATTR_SEQUENCE = "sequence"
ATTR_DELAY = "delay"
ATTR_ENTRY_ID = "entry_id"

SEND_KEY_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY_ID): cv.string,
        vol.Exclusive(ATTR_KEY, "payload"): cv.string,
        vol.Exclusive(ATTR_SEQUENCE, "payload"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_DELAY, default=0.25): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=5.0)
        ),
    },
    required=True,
)

CARD_URL = "/ccsmusdo/ccsmusdo-keypad-card.js"
CARD_PATH = Path(__file__).parent / "www" / "ccsmusdo-keypad-card.js"

async def async_setup(hass, config):
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_PATH), cache_headers=False)]
    )
    add_extra_js_url(hass, CARD_URL)
    return True


def _resolve_local_ip(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> str:
    """Resolve the local IP the panel should dial back to."""
    if configured := entry.options.get("local_ip") or entry.data.get("local_ip"):
        return str(configured)
    try:
        internal_url = get_url(hass, prefer_external=False)
        host = internal_url.split("://", 1)[-1].split(":", 1)[0].strip("/")
        if host:
            return host
    except Exception:  # noqa: BLE001
        pass
    return "0.0.0.0"


async def async_setup_entry(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> bool:
    """Set up HA-ccsMuSDO from a config entry."""
    panel_ip = entry.data[CONF_HOST]
    xml_port = int(entry.options.get(CONF_PORT, entry.data.get(CONF_PORT, 20002)))
    hijack_port = int(entry.options.get("hijack_port", entry.data.get("hijack_port", 20000)))
    local_ip = _resolve_local_ip(hass, entry)
    callback_port = int(entry.options.get("listen_port", entry.data.get("listen_port", 23456)))
    keypad_id = int(entry.options.get("keypad_id", entry.data.get("keypad_id", 1)))
    scan_interval = int(
        entry.options.get(CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    )

    client = CCSMuSDOClient(
        host=panel_ip,
        pincode=entry.data.get(CONF_PIN, ""),
        device_key=entry.data.get(CONF_DEVICE_KEY, ""),
        port=xml_port,
    )
    coordinator = CCSMuSDODataCoordinator(hass, client, entry, scan_interval)
    entry.runtime_data = coordinator

    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    keypad = VirtualKeypad(
        panel_ip=panel_ip,
        local_ip=local_ip,
        panel_port=hijack_port,
        listen_port=callback_port,
        keypad_id=keypad_id,
        on_state_change=lambda s: hass.loop.call_soon_threadsafe(
            coordinator.set_keypad_state, s
        ),
    )
    coordinator.keypad = keypad
    ##await keypad.start()

    _register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> bool:
    """Unload a config entry and stop the virtual keypad session."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    coordinator = entry.runtime_data
    if coordinator is not None and coordinator.keypad is not None:
        await coordinator.keypad.stop()
    return unload_ok


def _register_services(hass: HomeAssistant) -> None:
    """Register domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_SEND_KEY):
        return

    async def _handle_send_key(call: ServiceCall) -> None:
        target_entry_id: str | None = call.data.get(ATTR_ENTRY_ID)
        entries: list[CCSMuSDOConfigEntry] = hass.config_entries.async_entries(DOMAIN)
        if not entries:
            raise HomeAssistantError("No ccsMuSDO config entries are loaded.")

        if target_entry_id:
            entry = next((e for e in entries if e.entry_id == target_entry_id), None)
            if entry is None:
                raise HomeAssistantError(f"Unknown entry_id: {target_entry_id}")
        else:
            entry = entries[0]

        coordinator = entry.runtime_data
        if coordinator.session_mode != "keypad":
            raise HomeAssistantError(
                "Schakel eerst de sessiemodus naar 'keypad'."
            )

        keypad = coordinator.keypad
        if keypad is None or not keypad.is_connected:
            raise HomeAssistantError("Virtual keypad is not currently connected.")

        delay: float = call.data[ATTR_DELAY]
        try:
            if (key := call.data.get(ATTR_KEY)) is not None:
                norm = key.strip().lower()
                if norm not in KNOWN_KEYS:
                    raise HomeAssistantError(f"Unknown keypad key: {key!r}")
                await keypad.send_key(norm)
            elif (seq := call.data.get(ATTR_SEQUENCE)) is not None:
                await keypad.send_sequence(seq, delay=delay)
        except (ValueError, ConnectionError, OSError) as err:
            raise HomeAssistantError(f"Failed to send keypad input: {err}") from err

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_KEY,
        _handle_send_key,
        schema=SEND_KEY_SCHEMA,
    )