from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PIN, CONF_PORT
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .client import CCSMuSDOClient, CCSMuSDOError
from .const import CONF_DEVICE_KEY, DEFAULT_PORT, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_SCAN_INTERVAL = "scan_interval"


class CCSMuSDOConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow voor ASB Security ccsMuSDO."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_host: str | None = None
        self._discovered_mac: str | None = None

    async def async_step_dhcp(
        self, discovery_info: DhcpServiceInfo
    ) -> FlowResult:
        """Handelt DHCP-detectie af voor een ccsMuSDO-paneel."""
        formatted_mac = (
            format_mac(discovery_info.macaddress)
            if discovery_info.macaddress
            else None
        )
        if formatted_mac:
            self._discovered_mac = formatted_mac
            await self.async_set_unique_id(formatted_mac)
            self._abort_if_unique_id_configured(
                updates={CONF_HOST: discovery_info.ip}
            )

        self._discovered_host = discovery_info.ip
        display_name = (
            formatted_mac or discovery_info.hostname or discovery_info.ip
        )
        self.context["title_placeholders"] = {
            "name": display_name,
            "host": discovery_info.ip,
        }
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
            pin = user_input[CONF_PIN].strip()
            device_key = user_input[CONF_DEVICE_KEY].strip()
            scan_interval = int(
                user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            )

            unique_id = self._discovered_mac or f"{host}:{port}"
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured(updates={CONF_HOST: host})

            client = CCSMuSDOClient(
                host=host,
                pincode=pin,
                device_key=device_key,
                port=port,
            )

            product_name: str | None = None
            try:
                snapshot = await client.async_fetch_snapshot()
                product_name = snapshot.product or client.product
            except CCSMuSDOError as err:
                _LOGGER.warning("Verbindingstest met ccsMuSDO mislukt: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Onverwachte fout tijdens verbindingstest met ccsMuSDO")
                errors["base"] = "unknown"
            finally:
                await client.close()

            if not errors:
                entry_title = product_name or f"ccsMuSDO ({host})"
                return self.async_create_entry(
                    title=entry_title,
                    data={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_PIN: pin,
                        CONF_DEVICE_KEY: device_key,
                    },
                    options={
                        CONF_SCAN_INTERVAL: scan_interval,
                    },
                )

        default_host = self._discovered_host or vol.UNDEFINED

        data_schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=default_host): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
                vol.Required(CONF_PIN): str,
                vol.Required(CONF_DEVICE_KEY): str,
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): vol.All(int, vol.Range(min=5, max=300)),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> CCSMuSDOOptionsFlow:
        return CCSMuSDOOptionsFlow(config_entry)


class CCSMuSDOOptionsFlow(config_entries.OptionsFlow):
    """Opties zoals poll-interval."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_interval = self._config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL, default=current_interval
                    ): vol.All(int, vol.Range(min=5, max=300))
                }
            ),
        )