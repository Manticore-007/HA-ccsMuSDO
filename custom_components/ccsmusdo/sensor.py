from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import CONF_HOST, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .client import PanelSnapshot, ZoneInfo
from .const import DOMAIN
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator


def _has_bit(value: int, bit: int) -> bool:
    """Controleert of 0-based bit-index aanstaat (dec2bin(x, n) => bit n-1)."""
    return bool(value & (1 << bit))


def _active_bits(value: int, max_bit: int = 15) -> list[int]:
    return [bit for bit in range(max_bit + 1) if _has_bit(value, bit)]


def _classify_zone_state(state: int | None) -> str | None:
    """
    Vertaalt CURR_STATE naar paneelstatus voor de zone-sensor:
    - 'bypassed'
    - 'trouble'
    - 'tamper'
    - 'open'
    - 'safe'
    """
    if state is None:
        return None

    b0 = _has_bit(state, 0)
    b1 = _has_bit(state, 1)
    b2 = _has_bit(state, 2)
    b6 = _has_bit(state, 6)
    b7 = _has_bit(state, 7)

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


def _icon_for_state(status: str | None) -> str:
    if status == "safe":
        return "mdi:shield-check"
    if status == "open":
        return "mdi:door-open"
    if status == "tamper":
        return "mdi:shield-alert"
    if status == "trouble":
        return "mdi:alert-circle"
    if status == "bypassed":
        return "mdi:shield-off"
    return "mdi:help-circle-outline"


def _connection_uptime_hms(coordinator: CCSMuSDODataCoordinator) -> str | None:
    started_at = coordinator.session_started_at
    if started_at is None:
        return None
    total_seconds = max(0, int((dt_util.utcnow() - started_at).total_seconds()))
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    time_part = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    if days > 0:
        return f"{days}d {time_part}"
    return time_part


def _panel_device_info(entry: CCSMuSDOConfigEntry) -> DeviceInfo:
    host = entry.data.get(CONF_HOST, entry.entry_id)
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"ASB ccsMuSDO ({host})",
        manufacturer="ASB Security",
        model="ccsMuSDO CCS7100",
    )


@dataclass(frozen=True, kw_only=True)
class CCSMuSDOSensorDescription(SensorEntityDescription):
    """Beschrijving voor diagnostische sensoren op basis van de coördinator."""

    value_fn: Callable[[CCSMuSDODataCoordinator], Any]
    attributes_fn: Callable[[CCSMuSDODataCoordinator], dict[str, Any]] | None = None


DIAGNOSTIC_SENSORS: tuple[CCSMuSDOSensorDescription, ...] = (
    CCSMuSDOSensorDescription(
        key="system_state",
        name="Systeemstatus",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:shield-sync-outline",
        value_fn=lambda c: c.system_state,
        attributes_fn=lambda c: {
            "ready_to_arm": c.ready_to_arm,
            "has_troubles": c.has_troubles,
            "open_zones_count": len(c.open_zones_list),
            "troubles_count": len(c.troubles_list),
        },
    ),
    CCSMuSDOSensorDescription(
        key="troubles_count",
        name="Storingen",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:alert-circle-outline",
        value_fn=lambda c: len(c.troubles_list),
        attributes_fn=lambda c: {
            "has_troubles": c.has_troubles,
            "troubles": c.troubles_list,
        },
    ),
    CCSMuSDOSensorDescription(
        key="open_zones_count",
        name="Open zones",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:door-open",
        value_fn=lambda c: len(c.open_zones_list),
        attributes_fn=lambda c: {
            "open_zones": c.open_zones_list,
        },
    ),
    CCSMuSDOSensorDescription(
        key="connection_uptime",
        name="Verbindingstijd",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:timer-outline",
        value_fn=_connection_uptime_hms,
    ),
    CCSMuSDOSensorDescription(
        key="product",
        name="Product",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:chip",
        value_fn=lambda c: c.product,
    ),
    CCSMuSDOSensorDescription(
        key="version",
        name="Versie",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:tag-outline",
        value_fn=lambda c: c.version,
    ),
    CCSMuSDOSensorDescription(
        key="udid",
        name="UDID",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:identifier",
        value_fn=lambda c: c.udid,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        CCSMuSDODiagnosticSensor(coordinator, entry, description)
        for description in DIAGNOSTIC_SENSORS
    ]

    snapshot: PanelSnapshot | None = coordinator.data
    if snapshot:
        for zone_id in sorted(
            snapshot.zones.keys(),
            key=lambda item: int(item) if item.isdigit() else 999999,
        ):
            entities.append(CCSMuSDOZoneSensor(coordinator, entry, zone_id))

    async_add_entities(entities)


class CCSMuSDODiagnosticSensor(
    CoordinatorEntity[CCSMuSDODataCoordinator], SensorEntity
):
    """Diagnostische sensor op basis van AreasDiagnosticsModel-toestanden en storingen."""

    entity_description: CCSMuSDOSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        description: CCSMuSDOSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = _panel_device_info(entry)

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and (
                self.coordinator.data is not None
                or self.entity_description.key
                in {"product", "version", "udid", "connection_uptime"}
            )
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data or not self.entity_description.attributes_fn:
            return {}
        return self.entity_description.attributes_fn(self.coordinator)


class CCSMuSDOZoneSensor(
    CoordinatorEntity[CCSMuSDODataCoordinator], SensorEntity
):
    """Enkele sensor per zone met paneelstatus als hoofdwaarde en details in attributen."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        zone_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._zone_id = zone_id
        self._attr_unique_id = f"{entry.entry_id}_zone_sensor_{zone_id}"

        zone = self._zone
        self._attr_name = zone.name if zone else f"Zone {zone_id}"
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
        )

    @property
    def native_value(self) -> str | None:
        zone = self._zone
        if zone is None:
            return None
        return _classify_zone_state(zone.curr_state)

    @property
    def icon(self) -> str:
        return _icon_for_state(self.native_value)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        zone = self._zone
        if zone is None:
            return {}

        status = _classify_zone_state(zone.curr_state)
        bits = _active_bits(zone.curr_state) if zone.curr_state is not None else []
        bypass_flag = zone.bypass in ("1", "true", "True")

        return {
            "zone_id": zone.zone_id,
            "zone_type": zone.zone_type,
            "raw_curr_state": zone.curr_state,
            "active_bits": bits,
            "open": status == "open",
            "safe": status == "safe",
            "tamper": status == "tamper",
            "trouble": status == "trouble",
            "bypassed": status == "bypassed" or bypass_flag,
            "bypass_raw": zone.bypass,
            "areas": zone.areas,
        }