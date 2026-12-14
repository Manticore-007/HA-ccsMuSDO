from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    CCSMuSDOClient,
    CCSMuSDODisconnectedError,
    CCSMuSDOError,
    PanelSnapshot,
    TroubleInfo,
)
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

type CCSMuSDOConfigEntry = ConfigEntry[CCSMuSDODataCoordinator]


class CCSMuSDODataCoordinator(DataUpdateCoordinator[PanelSnapshot]):
    """Coördinator die periodiek areas, zones en storingen opvraagt bij de ccsMuSDO."""

    config_entry: CCSMuSDOConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: CCSMuSDOClient,
        entry: CCSMuSDOConfigEntry,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=scan_interval),
            config_entry=entry,
        )
        self.client = client
        self.last_area_error: dict[str, str] = {}

    @property
    def connection_enabled(self) -> bool:
        return self.client.connection_enabled

    @property
    def active_troubles(self) -> list[TroubleInfo]:
        if not self.data:
            return []
        return list(self.data.troubles.values())

    async def _async_update_data(self) -> PanelSnapshot:
        if not self.client.connection_enabled:
            if self.data is not None:
                return self.data
            return PanelSnapshot()

        try:
            return await self.client.async_fetch_snapshot(previous=self.data)
        except CCSMuSDODisconnectedError:
            if self.data is not None:
                return self.data
            return PanelSnapshot()
        except CCSMuSDOError as err:
            raise UpdateFailed(f"Fout bij ophalen ccsMuSDO-status: {err}") from err

    async def async_set_connection_enabled(self, enabled: bool) -> None:
        try:
            await self.client.set_connection_enabled(enabled)
        except CCSMuSDOError as err:
            raise HomeAssistantError(
                f"Fout bij {'verbinden met' if enabled else 'verbreken van'} ccsMuSDO: {err}"
            ) from err

        if enabled:
            await self.async_request_refresh()
        else:
            self.async_set_updated_data(self.data or PanelSnapshot())

    async def async_set_area_state(self, area_id: str, new_state: int) -> None:
        try:
            updated_snapshot = await self.client.async_set_area_state(
                area_id, new_state, previous=self.data
            )
        except CCSMuSDOError as err:
            message = str(err)
            self.last_area_error[area_id] = message
            self.async_set_updated_data(self.data or PanelSnapshot())
            raise HomeAssistantError(message) from err

        self.last_area_error.pop(area_id, None)
        self.async_set_updated_data(updated_snapshot)

    async def async_set_zone_bypass(self, zone_id: str, bypass: int) -> None:
        try:
            updated_snapshot = await self.client.async_set_zone_bypass(
                zone_id, bypass, previous=self.data
            )
        except CCSMuSDOError as err:
            raise HomeAssistantError(f"Fout bij bypassen van zone {zone_id}: {err}") from err

        self.async_set_updated_data(updated_snapshot)