from __future__ import annotations

from datetime import datetime, timedelta
import logging
import time
import asyncio
from typing import Any
from .keypad import KeypadState, VirtualKeypad

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    CCSMuSDOClient,
    CCSMuSDODisconnectedError,
    CCSMuSDOError,
    KeypadInfo,
    OutputInfo,
    PanelSnapshot,
    ZoneInfo,
    SystemInfo,
)
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

type CCSMuSDOConfigEntry = ConfigEntry[CCSMuSDODataCoordinator]

# Bitmask-constanten conform AreasDiagnosticsModel / BinaryUtils
BIT_0 = 1 << 0  # 1
BIT_1 = 1 << 1  # 2
BIT_2 = 1 << 2  # 4
BIT_3 = 1 << 3  # 8
BIT_4 = 1 << 4  # 16
BIT_5 = 1 << 5  # 32
BIT_6 = 1 << 6  # 64
BIT_7 = 1 << 7  # 128

# Storingscodes conform AreasDiagnosticsModel.AREA_TROUBLE_CODE_*
TROUBLE_CODE_LABELS: dict[int, str] = {
    1: "230V",
    3: "battery_voltage",
    4: "battery_current",
    5: "battery_test",
    6: "battery_temperature",
    9: "tamper_switch",
    16: "input_tamper",
    17: "input_trouble",
    18: "anti_masking_alarm",
}


def _has_bits(value: int, required: int = 0, excluded: int = 0) -> bool:
    """Return True if all required bits are set and all excluded bits are clear."""
    return (value & required) == required and (value & excluded) == 0


def has_bit(value: int, bit: int) -> bool:
    """Controleert of 0-based bit-index aanstaat."""
    return bool(value & (1 << bit))


def is_zone_bypassed(zone: ZoneInfo | None) -> bool:
    """Bepaalt of een zone is overbrugd via BYPASS-vlag of bit 7 in CURR_STATE."""
    if zone is None:
        return False
    if zone.bypass in ("1", "true", "True"):
        return True
    if zone.curr_state is not None and has_bit(zone.curr_state, 7):
        return True
    return False


def classify_zone_state(state: int | None) -> str | None:
    """
    Vertaalt CURR_STATE naar paneelstatus:
    - 'bypassed'
    - 'trouble'
    - 'tamper'
    - 'open'
    - 'safe'
    """
    if state is None:
        return None

    b0 = has_bit(state, 0)
    b1 = has_bit(state, 1)
    b2 = has_bit(state, 2)
    b6 = has_bit(state, 6)
    b7 = has_bit(state, 7)

    if b7:
        return "bypassed"
    if (b0 and b1 and not b2) or (not b0 and b1 and b2 and b6):
        return "trouble"
    if not b0 and b1 and not b2:
        return "tamper"
    if (b0 and b1 and b2) or (not b0 and not b1 and b2):
        return "open"
    if b0 and not b1 and not b2:
        return "safe"
    return f"state_{state}"


def is_zone_open(zone: ZoneInfo) -> bool:
    """Bepaalt op basis van CURR_STATE en bypass-status of een zone open staat."""
    if is_zone_bypassed(zone):
        return False
    return classify_zone_state(zone.curr_state) == "open"


def get_open_zones(snapshot: PanelSnapshot | None) -> list[dict[str, Any]]:
    """Geeft een lijst van actueel open zones terug zonder dubbele tellingen."""
    if not snapshot:
        return []

    if snapshot.zones:
        open_items: list[dict[str, Any]] = []
        sorted_zones = sorted(
            snapshot.zones.values(),
            key=lambda z: int(z.zone_id) if z.zone_id.isdigit() else 999999,
        )
        for zone in sorted_zones:
            if not is_zone_open(zone):
                continue
            area_ids = zone.areas or []
            primary_area_id = area_ids[0] if area_ids else None
            primary_area = snapshot.areas.get(primary_area_id) if primary_area_id else None
            open_items.append(
                {
                    "id": zone.zone_id,
                    "name": zone.name,
                    "area_id": primary_area_id,
                    "area_name": primary_area.name if primary_area else None,
                    "areas": area_ids,
                }
            )
        return open_items

    seen_names: set[str] = set()
    fallback_items: list[dict[str, Any]] = []
    for area in snapshot.areas.values():
        for oz_name in area.open_zones:
            if oz_name in seen_names:
                continue
            seen_names.add(oz_name)
            fallback_items.append(
                {
                    "name": oz_name,
                    "area_id": area.area_id,
                    "area_name": area.name,
                }
            )
    return fallback_items


def area_is_in_alarm(state: int | None) -> bool:
    return state is not None and bool(state & BIT_7)


def area_is_entry_delay(state: int | None) -> bool:
    return state is not None and _has_bits(
        state, required=BIT_0 | BIT_1, excluded=BIT_2 | BIT_3
    )


def area_is_exit_delay(state: int | None) -> bool:
    return state is not None and _has_bits(
        state, required=BIT_2, excluded=BIT_0 | BIT_1 | BIT_3
    )


def area_is_auto_arming(state: int | None) -> bool:
    return state is not None and _has_bits(
        state, required=BIT_0 | BIT_2, excluded=BIT_1 | BIT_3
    )


def area_is_in_walk_test(state: int | None) -> bool:
    return state is not None and _has_bits(
        state, required=BIT_0 | BIT_1 | BIT_2, excluded=BIT_3
    )


def area_has_ready_or_not_ready_bit(state: int | None) -> bool:
    return state is not None and _has_bits(
        state, required=BIT_0, excluded=BIT_1 | BIT_2 | BIT_3
    )


def area_is_away_armed(state: int | None) -> bool:
    return state is not None and _has_bits(
        state,
        required=BIT_1,
        excluded=BIT_0 | BIT_2 | BIT_3 | BIT_4 | BIT_5 | BIT_6,
    )


def area_is_stay_armed(state: int | None) -> bool:
    return state is not None and _has_bits(
        state,
        required=BIT_1 | BIT_6,
        excluded=BIT_0 | BIT_2 | BIT_3 | BIT_4 | BIT_5,
    )


def area_is_no_entry_armed(state: int | None) -> bool:
    return state is not None and _has_bits(
        state,
        required=BIT_1 | BIT_5,
        excluded=BIT_0 | BIT_2 | BIT_3 | BIT_4 | BIT_6,
    )


def area_is_any_armed(state: int | None) -> bool:
    return (
        area_is_away_armed(state)
        or area_is_stay_armed(state)
        or area_is_no_entry_armed(state)
    )


def compute_system_state(snapshot: PanelSnapshot | None) -> str:
    """Compute system state matching AreasDiagnosticsModel.updateAndGetSystemState."""
    if not snapshot or not snapshot.areas:
        return "systemIsInUnknownState"

    states = [area.curr_state for area in snapshot.areas.values() if area.curr_state is not None]
    if not states:
        return "systemIsInUnknownState"

    if any(area_is_in_alarm(s) for s in states):
        return "systemIsInAlarm"
    if any(area_is_entry_delay(s) for s in states):
        return "systemIsInEntryDelay"
    if any(area_is_exit_delay(s) for s in states):
        return "systemIsExitDelay"
    if any(area_is_auto_arming(s) for s in states):
        return "systemIsAutoArming"

    any_armed = any(area_is_any_armed(s) for s in states)
    any_ready_bit = any(area_has_ready_or_not_ready_bit(s) for s in states)

    open_zones_count = len(get_open_zones(snapshot))
    has_open_zones = open_zones_count > 0
    has_troubles = bool(snapshot.troubles) or any(
        bool(area.troubles) for area in snapshot.areas.values()
    )

    if any_armed and any_ready_bit:
        return (
            "systemIsPartiallyArmedTroubles"
            if has_troubles
            else "systemIsPartiallyArmed"
        )
    if any(area_is_away_armed(s) for s in states):
        return "systemIsFullyArmed"
    if any(area_is_stay_armed(s) for s in states):
        return "systemIsStayArmed"
    if any(area_is_no_entry_armed(s) for s in states):
        return "systemIsNoEntryArmed"
    if any(area_is_in_walk_test(s) for s in states):
        return "systemIsInWalkTest"

    if any_ready_bit:
        if has_troubles and has_open_zones:
            return "systemIsNotReadyToArm"
        if has_troubles:
            return "systemIsReadyToArmTroubles"
        if has_open_zones:
            return "systemIsNotReadyToArm"
        return "systemIsReadyToArm"

    return "systemIsInUnknownState"


class CCSMuSDODataCoordinator(DataUpdateCoordinator[PanelSnapshot]):
    """Coordinator voor het ophalen en schakelen van het ASB Security ccsMuSDO-paneel."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: CCSMuSDOClient,
        entry: CCSMuSDOConfigEntry,
        scan_interval: timedelta | int,
    ) -> None:
        interval = (
            scan_interval
            if isinstance(scan_interval, timedelta)
            else timedelta(seconds=scan_interval)
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"ASB ccsMuSDO ({entry.entry_id})",
            update_interval=interval,
        )
        self.client = client
        self.entry = entry
        self._keypad_write_until: float = 0.0
        self._output_write_until: float = 0.0
        self.keypad: VirtualKeypad | None = None
        self.keypad_state: KeypadState | None = None
        self._mode_lock = asyncio.Lock()
        self.session_mode: str = "xml"  # "xml" | "keypad"

    def set_keypad_state(self, state: KeypadState) -> None:
        """Store latest keypad state and notify entities without polling."""
        self.keypad_state = state
        self.async_update_listeners()

    @property
    def connection_enabled(self) -> bool:
        return self.client.connection_enabled

    @property
    def session_started_at(self) -> datetime | None:
        if not self.client.connection_enabled or not self.client.is_connected:
            return None
        if self.data and self.data.session_started_at:
            return self.data.session_started_at
        return self.client.session_started_at

    @property
    def product(self) -> str | None:
        if self.data and self.data.product:
            return self.data.product
        return self.client.product

    @property
    def version(self) -> str | None:
        if self.data and self.data.version:
            return self.data.version
        return self.client.version

    @property
    def udid(self) -> str | None:
        if self.data and self.data.udid:
            return self.data.udid
        return self.client.udid

    @property
    def device_info(self) -> DeviceInfo:
        host = self.entry.data.get(CONF_HOST, self.entry.entry_id)
        device_name = self.product or self.entry.title or f"ASB ccsMuSDO ({host})"
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry.entry_id)},
            name=device_name,
            manufacturer="ASB Security",
            model=self.product or "ccsMuSDO CCS7100",
            sw_version=self.version,
        )

    @property
    def system_state(self) -> str:
        return compute_system_state(self.data)

    @property
    def open_zones_list(self) -> list[dict[str, Any]]:
        return get_open_zones(self.data)

    @property
    def users_list(self) -> list[dict[str, Any]]:
        if not self.data or not self.data.users:
            return []
        return [
            user.to_public_dict()
            for user in sorted(
                self.data.users.values(),
                key=lambda u: int(u.user_id) if u.user_id.isdigit() else 999999,
            )
        ]

    @property
    def mbus_devices_list(self) -> list[dict[str, Any]]:
        if not self.data or not self.data.mbus_devices:
            return []
        return [
            dev.to_dict()
            for dev in sorted(
                self.data.mbus_devices.values(),
                key=lambda d: int(d.mbus_id) if d.mbus_id.isdigit() else 999999,
            )
        ]

    @property
    def system_config(self) -> SystemInfo | None:
        if not self.data:
            return None
        return self.data.system_config

    @property
    def troubles_list(self) -> list[dict[str, Any]]:
        if not self.data:
            return []
        result: list[dict[str, Any]] = []
        for tr in self.data.troubles.values():
            code_int: int | None = None
            if tr.trouble_code and tr.trouble_code.isdigit():
                code_int = int(tr.trouble_code)
            result.append(
                {
                    "id": tr.trouble_id,
                    "name": tr.name,
                    "trouble_code": tr.trouble_code,
                    "type_label": (
                        TROUBLE_CODE_LABELS.get(code_int, f"unknown_{code_int}")
                        if code_int is not None
                        else None
                    ),
                    "source_code": tr.source_code,
                }
            )
        if not result:
            for area in self.data.areas.values():
                for tr_name in area.troubles:
                    result.append(
                        {
                            "name": tr_name,
                            "area_id": area.area_id,
                            "area_name": area.name,
                        }
                    )
        return result

    @property
    def areas_summary_list(self) -> list[dict[str, Any]]:
        if not self.data:
            return []
        all_open = get_open_zones(self.data)
        return [
            {
                "id": area.area_id,
                "name": area.name,
                "curr_state": area.curr_state,
                "in_alarm": area_is_in_alarm(area.curr_state),
                "entry_delay": area_is_entry_delay(area.curr_state),
                "exit_delay": area_is_exit_delay(area.curr_state),
                "away_armed": area_is_away_armed(area.curr_state),
                "stay_armed": area_is_stay_armed(area.curr_state),
                "open_zones_count": sum(
                    1
                    for oz in all_open
                    if area.area_id in (oz.get("areas") or ([oz["area_id"]] if oz.get("area_id") else []))
                ),
                "troubles_count": len(area.troubles),
            }
            for area in self.data.areas.values()
        ]

    @property
    def has_troubles(self) -> bool:
        return len(self.troubles_list) > 0

    @property
    def ready_to_arm(self) -> bool:
        return self.system_state in {
            "systemIsReadyToArm",
            "systemIsReadyToArmTroubles",
        }

    async def async_set_session_mode(self, mode: str) -> None:
        """Switch exclusively between XML polling and VirtualKeypad hijacking."""
        if mode not in ("xml", "keypad"):
            raise ValueError(f"Unsupported session mode: {mode}")

        async with self._mode_lock:
            if mode == "keypad":
                # 1. XML-sessie netjes sluiten en polling pauzeren
                await self.client.set_connection_enabled(False)
                await asyncio.sleep(0.75)

                # 2. Virtueel keypad starten
                if self.keypad is not None:
                    await self.keypad.start()

                self.session_mode = "keypad"
                self.async_update_listeners()
                return

            # mode == "xml"
            # 1. Keypad en reconnect-lus volledig stoppen
            if self.keypad is not None:
                await self.keypad.stop()
            await asyncio.sleep(0.75)

            # 2. XML-verbinding weer aanzetten en direct verversen
            await self.client.set_connection_enabled(True)
            self.session_mode = "xml"
            await self.async_request_refresh()

    async def _async_update_data(self) -> PanelSnapshot:
        if self.session_mode == "keypad" or not self.client.connection_enabled:
            if self.data is not None:
                self.data.session_started_at = None
                return self.data
            return PanelSnapshot(
                product=self.client.product,
                version=self.client.version,
                udid=self.client.udid,
            )

        previous_snapshot = self.data
        try:
            snapshot = await self.client.async_fetch_snapshot(previous=previous_snapshot)
            now = time.monotonic()
            if previous_snapshot is not None and now < self._keypad_write_until:
                snapshot.keypads = {
                    k: KeypadInfo(**v.__dict__)
                    for k, v in previous_snapshot.keypads.items()
                }
            if previous_snapshot is not None and now < self._output_write_until:
                snapshot.outputs = {
                    k: OutputInfo(
                        **{**v.__dict__, "output_triggers": list(v.output_triggers)}
                    )
                    for k, v in previous_snapshot.outputs.items()
                }
            return snapshot
        except CCSMuSDODisconnectedError:
            if self.data is not None:
                self.data.session_started_at = None
                return self.data
            return PanelSnapshot(
                product=self.client.product,
                version=self.client.version,
                udid=self.client.udid,
            )
        except CCSMuSDOError as err:
            if self.data is not None:
                self.data.session_started_at = None
            raise UpdateFailed(f"Fout bij ophalen van ASB ccsMuSDO-status: {err}") from err
        except Exception as err:
            if self.data is not None:
                self.data.session_started_at = None
            raise UpdateFailed(f"Onverwachte fout bij ASB ccsMuSDO: {err}") from err

    async def async_set_connection_enabled(self, enabled: bool) -> None:
        try:
            await self.client.set_connection_enabled(enabled)
            if enabled:
                await self.async_request_refresh()
            else:
                if self.data is not None:
                    self.data.session_started_at = None
                self.async_update_listeners()
        except CCSMuSDOError as err:
            raise UpdateFailed(str(err)) from err

    async def async_set_all_areas_state(self, new_state: int) -> None:
        """Schakel alle bekende areas (of area '1' als fallback) naar new_state."""
        area_ids = list(self.data.areas.keys()) if self.data and self.data.areas else ["1"]
        snapshot = self.data
        updated = False
        try:
            for area_id in area_ids:
                try:
                    snapshot = await self.client.async_set_area_state(
                        area_id=area_id,
                        new_state=new_state,
                        previous=snapshot,
                    )
                except CCSMuSDOError as err:
                    raise UpdateFailed(f"Area {area_id}: {err}") from err
                updated = True
        finally:
            if updated and snapshot is not None:
                self.async_set_updated_data(snapshot)

    async def async_set_zone_bypass(self, zone_id: str, bypass: int) -> None:
        try:
            snapshot = await self.client.async_set_zone_bypass(
                zone_id=zone_id,
                bypass=bypass,
                previous=self.data,
            )
        except CCSMuSDOError as err:
            raise UpdateFailed(str(err)) from err

        self.async_set_updated_data(snapshot)

    async def async_set_output_state(
        self,
        output_id: str,
        *,
        curr_state: int | None = None,
        x10_dim_value: int | None = None,
    ) -> None:
        previous_snapshot = self.data
        self._output_write_until = time.monotonic() + 3.0

        if previous_snapshot is not None and x10_dim_value is not None:
            optimistic = self.client._new_snapshot(previous_snapshot)
            out = optimistic.outputs.get(output_id)
            if out is not None:
                out.x10_dim_value = max(0, min(22, int(x10_dim_value)))
                out.curr_state = 1 if out.x10_dim_value > 0 else 0
                self.async_set_updated_data(optimistic)

        try:
            snapshot = await self.client.async_set_output_state(
                output_id=output_id,
                curr_state=curr_state,
                x10_dim_value=x10_dim_value,
                previous=self.data or previous_snapshot,
            )
        except CCSMuSDOError as err:
            if previous_snapshot is not None:
                self.async_set_updated_data(previous_snapshot)
            raise UpdateFailed(str(err)) from err

        self._output_write_until = time.monotonic() + 3.0
        self.async_set_updated_data(snapshot)

    async def async_set_keypad_rgb(
        self,
        keypad_id: str,
        channel_key: str,
        rgb: tuple[int, int, int],
    ) -> None:
        """Update one RGB color group on a keypad optimistically without UI bounce."""
        previous_snapshot = self.data
        self._keypad_write_until = time.monotonic() + 3.0

        if previous_snapshot is not None:
            optimistic = self.client._new_snapshot(previous_snapshot)
            kp = optimistic.keypads.get(keypad_id)
            if kp is not None:
                setattr(kp, channel_key, rgb)
                self.async_set_updated_data(optimistic)

        kwargs: dict[str, tuple[int, int, int]] = {channel_key: rgb}
        try:
            snapshot = await self.client.async_set_keypad_colors(
                keypad_id=keypad_id,
                previous=self.data or previous_snapshot,
                **kwargs,
            )
        except CCSMuSDOError as err:
            if previous_snapshot is not None:
                self.async_set_updated_data(previous_snapshot)
            raise UpdateFailed(str(err)) from err

        self._keypad_write_until = time.monotonic() + 3.0
        self.async_set_updated_data(snapshot)

    async def async_update_user(
        self,
        user_id: str,
        *,
        name: str | None = None,
        pin: str | None = None,
        options: int | None = None,
        method: int | None = None,
        areas: list[str] | None = None,
    ) -> None:
        try:
            snapshot = await self.client.async_update_user(
                user_id=user_id,
                name=name,
                pin=pin,
                options=options,
                method=method,
                areas=areas,
                previous=self.data,
            )
        except CCSMuSDOError as err:
            raise UpdateFailed(str(err)) from err

        self.async_set_updated_data(snapshot)

    async def async_delete_user(self, user_id: str) -> None:
        try:
            snapshot = await self.client.async_delete_user(
                user_id=user_id,
                previous=self.data,
            )
        except CCSMuSDOError as err:
            raise UpdateFailed(str(err)) from err

        self.async_set_updated_data(snapshot)

    async def async_sync_time(self) -> None:
        """Synchronize the panel clock with Home Assistant's local time."""
        try:
            await self.client.async_sync_time()
        except CCSMuSDOError as err:
            raise UpdateFailed(str(err)) from err