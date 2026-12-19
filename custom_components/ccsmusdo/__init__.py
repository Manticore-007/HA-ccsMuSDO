from __future__ import annotations

import voluptuous as vol

from homeassistant.const import CONF_HOST, CONF_PIN, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .client import (
    CCSMuSDOClient,
    USER_OPT_AREA_MASTER_CODE,
    USER_OPT_ARM,
    USER_OPT_ARM_PARTLY,
    USER_OPT_BYPASS,
    USER_OPT_CANCEL_AUTO_ARM,
    USER_OPT_CHANGE_KEYPAD_SETTINGS,
    USER_OPT_DISARM,
    USER_OPT_DURESS_CODE,
    USER_OPT_SET_OUTPUTS,
    USER_OPT_START_WALKTEST,
    USER_OPT_WEB_ACCESS,
)
from .const import (
    CONF_DEVICE_KEY,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
]

SERVICE_CREATE_USER = "create_user"
SERVICE_UPDATE_USER = "update_user"
SERVICE_DELETE_USER = "delete_user"
SERVICE_SYNC_TIME = "sync_time"

_METHOD_MAP: dict[str, int] = {
    "pin_only": 1,
    "card_first": 2,
    "card_only": 3,
    "card_and_code": 4,
    "card_or_code": 5,
}

_PERMISSION_BITS: dict[str, int] = {
    "bypass": USER_OPT_BYPASS,
    "set_outputs": USER_OPT_SET_OUTPUTS,
    "arm": USER_OPT_ARM,
    "disarm": USER_OPT_DISARM,
    "cancel_auto_arm": USER_OPT_CANCEL_AUTO_ARM,
    "start_walktest": USER_OPT_START_WALKTEST,
    "change_keypad_settings": USER_OPT_CHANGE_KEYPAD_SETTINGS,
    "arm_partly": USER_OPT_ARM_PARTLY,
    "area_master_code": USER_OPT_AREA_MASTER_CODE,
    "duress_code": USER_OPT_DURESS_CODE,
    "web_access": USER_OPT_WEB_ACCESS,
}


def _coerce_method(value: int | str) -> int:
    if isinstance(value, int):
        if 1 <= value <= 5:
            return value
        raise vol.Invalid("method must be between 1 and 5")
    text = str(value).strip().lower()
    if text in _METHOD_MAP:
        return _METHOD_MAP[text]
    if text.isdigit() and 1 <= int(text) <= 5:
        return int(text)
    raise vol.Invalid(f"Invalid access method: {value}")


def _resolve_options(data: dict, base_options: int = 0) -> int | None:
    if "options" in data and data["options"] is not None:
        return int(data["options"])

    touched = False
    opts = base_options
    for field_name, bit in _PERMISSION_BITS.items():
        if field_name in data and data[field_name] is not None:
            touched = True
            if data[field_name]:
                opts |= 1 << bit
            else:
                opts &= ~(1 << bit)

    return opts if touched else None


_PERMISSION_SCHEMA_FIELDS = {
    vol.Optional(name): cv.boolean for name in _PERMISSION_BITS
}

_CREATE_USER_SCHEMA = vol.Schema(
    {
        vol.Required("name"): cv.string,
        vol.Required("pin"): cv.string,
        vol.Optional("method", default="pin_only"): _coerce_method,
        vol.Optional("options"): vol.All(vol.Coerce(int), vol.Range(min=0, max=65535)),
        vol.Optional("areas"): vol.All(cv.ensure_list, [cv.string]),
        **_PERMISSION_SCHEMA_FIELDS,
    }
)

_UPDATE_USER_SCHEMA = vol.Schema(
    {
        vol.Required("user_id"): cv.string,
        vol.Optional("name"): cv.string,
        vol.Optional("pin"): cv.string,
        vol.Optional("method"): _coerce_method,
        vol.Optional("options"): vol.All(vol.Coerce(int), vol.Range(min=0, max=65535)),
        vol.Optional("areas"): vol.All(cv.ensure_list, [cv.string]),
        **_PERMISSION_SCHEMA_FIELDS,
    }
)

_DELETE_USER_SCHEMA = vol.Schema(
    {
        vol.Required("user_id"): cv.string,
    }
)


def _get_active_coordinator(hass: HomeAssistant) -> CCSMuSDODataCoordinator:
    entries = hass.config_entries.async_entries(DOMAIN)
    for entry in entries:
        if hasattr(entry, "runtime_data") and entry.runtime_data is not None:
            return entry.runtime_data
    raise RuntimeError("No active ccsMuSDO integration entry found.")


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

    if not hass.services.has_service(DOMAIN, SERVICE_CREATE_USER):
        async def _handle_create_user(call: ServiceCall) -> None:
            coord = _get_active_coordinator(hass)
            options = _resolve_options(call.data, base_options=0)
            await coord.async_update_user(
                user_id="0",
                name=call.data["name"],
                pin=call.data["pin"],
                method=call.data.get("method", 1),
                options=0 if options is None else options,
                areas=call.data.get("areas"),
            )

        async def _handle_update_user(call: ServiceCall) -> None:
            coord = _get_active_coordinator(hass)
            user_id = call.data["user_id"]
            existing = coord.data.users.get(user_id) if coord.data else None
            base_options = existing.options if existing else 0
            options = _resolve_options(call.data, base_options=base_options)
            await coord.async_update_user(
                user_id=user_id,
                name=call.data.get("name"),
                pin=call.data.get("pin"),
                method=call.data.get("method"),
                options=options,
                areas=call.data.get("areas"),
            )

        async def _handle_delete_user(call: ServiceCall) -> None:
            coord = _get_active_coordinator(hass)
            await coord.async_delete_user(user_id=call.data["user_id"])

        async def _handle_sync_time(call: ServiceCall) -> None:
            coord = _get_active_coordinator(hass)
            await coord.async_sync_time()

        hass.services.async_register(
            DOMAIN, SERVICE_CREATE_USER, _handle_create_user, schema=_CREATE_USER_SCHEMA
        )
        hass.services.async_register(
            DOMAIN, SERVICE_UPDATE_USER, _handle_update_user, schema=_UPDATE_USER_SCHEMA
        )
        hass.services.async_register(
            DOMAIN, SERVICE_DELETE_USER, _handle_delete_user, schema=_DELETE_USER_SCHEMA
        )
        hass.services.async_register(
            DOMAIN, SERVICE_SYNC_TIME, _handle_sync_time
        )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> bool:
    """Verwijder platforms en sluit de TCP-verbinding netjes af."""
    unload_ok = await hass.config_entries.unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.client.close()
        remaining = [
            e for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id != entry.entry_id
        ]
        if not remaining:
            hass.services.async_remove(DOMAIN, SERVICE_CREATE_USER)
            hass.services.async_remove(DOMAIN, SERVICE_UPDATE_USER)
            hass.services.async_remove(DOMAIN, SERVICE_DELETE_USER)
            hass.services.async_remove(DOMAIN, SERVICE_SYNC_TIME)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: CCSMuSDOConfigEntry) -> None:
    """Herlaad de integratie bij gewijzigde opties."""
    await hass.config_entries.async_reload(entry.entry_id)
