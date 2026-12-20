from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable
from .keypad import KeypadState

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import LogEntryInfo, PanelSnapshot, ZoneInfo
from .coordinator import (
    CCSMuSDOConfigEntry,
    CCSMuSDODataCoordinator,
    classify_zone_state,
    has_bit,
    is_zone_bypassed,
)


def _active_bits(value: int, max_bit: int = 15) -> list[int]:
    return [bit for bit in range(max_bit + 1) if has_bit(value, bit)]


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


@dataclass(frozen=True, kw_only=True)
class CCSMuSDOSensorDescription(SensorEntityDescription):
    """Beschrijving voor diagnostische sensoren op basis van de coördinator."""

    value_fn: Callable[[CCSMuSDODataCoordinator], Any]
    attributes_fn: Callable[[CCSMuSDODataCoordinator], dict[str, Any]] | None = None


DIAGNOSTIC_SENSORS: tuple[CCSMuSDOSensorDescription, ...] = (
    CCSMuSDOSensorDescription(
        key="system_state",
        translation_key="system_state",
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
        translation_key="troubles_count",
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
        translation_key="open_zones_count",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:door-open",
        value_fn=lambda c: len(c.open_zones_list),
        attributes_fn=lambda c: {
            "open_zones": c.open_zones_list,
        },
    ),
    CCSMuSDOSensorDescription(
        key="users_count",
        translation_key="users_count",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:account-group",
        value_fn=lambda c: len(c.users_list),
        attributes_fn=lambda c: {
            "users": c.users_list,
        },
    ),
    CCSMuSDOSensorDescription(
        key="system_config",
        translation_key="system_config",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:cog-outline",
        value_fn=lambda c: c.system_config.name if c.system_config else None,
        attributes_fn=lambda c: c.system_config.to_dict() if c.system_config else {},
    ),
    CCSMuSDOSensorDescription(
        key="mbus_devices",
        translation_key="mbus_devices",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:expansion-card-variant",
        value_fn=lambda c: len(c.mbus_devices_list),
        attributes_fn=lambda c: {
            "devices": c.mbus_devices_list,
        },
    ),
    CCSMuSDOSensorDescription(
        key="connection_uptime",
        translation_key="connection_uptime",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:timer-outline",
        value_fn=lambda c: c.session_started_at,
    ),
    CCSMuSDOSensorDescription(
        key="product",
        translation_key="product",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:chip",
        value_fn=lambda c: c.product,
    ),
    CCSMuSDOSensorDescription(
        key="version",
        translation_key="version",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:tag-outline",
        value_fn=lambda c: c.version,
    ),
    CCSMuSDOSensorDescription(
        key="udid",
        translation_key="udid",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:identifier",
        value_fn=lambda c: c.udid,
    ),
)

KEYPAD_SENSORS: tuple[CCSMuSDOSensorDescription, ...] = (
    CCSMuSDOSensorDescription(
        key="keypad_line_1",
        translation_key="keypad_line_1",
        icon="mdi:television-classic",
        value_fn=lambda c: c.keypad_state.line1 if c.keypad_state else None,
    ),
    CCSMuSDOSensorDescription(
        key="keypad_line_2",
        translation_key="keypad_line_2",
        icon="mdi:television-classic",
        value_fn=lambda c: c.keypad_state.line2 if c.keypad_state else None,
    ),
    CCSMuSDOSensorDescription(
        key="keypad_lcd",
        translation_key="keypad_lcd",
        icon="mdi:monitor-dashboard",
        value_fn=lambda c: c.keypad_state.lcd_text if c.keypad_state else None,
        attributes_fn=lambda c: {
            "connected": bool(c.keypad_state and c.keypad_state.connected),
            "led_hex": c.keypad_state.led_hex if c.keypad_state else "",
            "led_bits": (
                " ".join(f"{b:08b}" for b in c.keypad_state.led_bytes)
                if c.keypad_state and c.keypad_state.led_bytes
                else ""
            ),
        },
    ),
    CCSMuSDOSensorDescription(
        key="keypad_led_hex",
        translation_key="keypad_led_hex",
        icon="mdi:led-strip",
        value_fn=lambda c: (
            c.keypad_state.led_hex
            if c.keypad_state and c.keypad_state.led_bytes
            else None
        ),
    ),
    CCSMuSDOSensorDescription(
        key="keypad_last_error",
        translation_key="keypad_last_error",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        icon="mdi:alert-circle-outline",
        value_fn=lambda c: c.keypad_state.last_error if c.keypad_state else None,
    ),
)

async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        *(
            CCSMuSDODiagnosticSensor(coordinator, entry, description)
            for description in DIAGNOSTIC_SENSORS
        ),
        CCSMuSDOLatestLogSensor(coordinator, entry),
        *(
            CCSMuSDODiagnosticSensor(coordinator, entry, description)
            for description in KEYPAD_SENSORS
        ),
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
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        if self.entity_description.key == "keypad_last_error":
            return bool(super().available and self.coordinator.connection_enabled)
        if self.entity_description.key.startswith("keypad_"):
            return bool(
                super().available
                and self.coordinator.connection_enabled
                and self.coordinator.keypad_state is not None
                and self.coordinator.keypad_state.connected
            )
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


class CCSMuSDOLatestLogSensor(
    CoordinatorEntity[CCSMuSDODataCoordinator], SensorEntity
):
    """Laatste bekende gebeurtenis uit de ccsMuSDO-historie."""

    _attr_has_entity_name = True
    _attr_translation_key = "latest_log"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_latest_log"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.data is not None
        )

    @property
    def _entries(self) -> list[LogEntryInfo]:
        if not self.coordinator.data:
            return []
        return self.coordinator.data.log_entries

    @property
    def native_value(self) -> str | None:
        entries = self._entries
        if not entries:
            return None
        return entries[0].description

    @property
    def icon(self) -> str:
        entries = self._entries
        if not entries:
            return "mdi:history"
        severity = entries[0].severity
        if severity == "RED":
            return "mdi:alarm-light"
        if severity == "YELLOW":
            return "mdi:alert"
        return "mdi:shield-check"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        entries = self._entries
        if not entries:
            return {"history": []}
        latest = entries[0]
        return {
            "id": latest.entry_id,
            "datetime": latest.local_datetime,
            "severity": latest.severity,
            "event": latest.event,
            "history": [
                {
                    "id": item.entry_id,
                    "datetime": item.local_datetime,
                    "severity": item.severity,
                    "event": item.event,
                    "description": item.description,
                }
                for item in entries[:10]
            ],
        }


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
        self._attr_device_info = coordinator.device_info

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
        return classify_zone_state(zone.curr_state)

    @property
    def icon(self) -> str:
        return _icon_for_state(self.native_value)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        zone = self._zone
        if zone is None:
            return {}

        status = classify_zone_state(zone.curr_state)
        bits = _active_bits(zone.curr_state) if zone.curr_state is not None else []

        return {
            "zone_id": zone.zone_id,
            "zone_type": zone.zone_type,
            "raw_curr_state": zone.curr_state,
            "active_bits": bits,
            "open": status == "open",
            "safe": status == "safe",
            "tamper": status == "tamper",
            "trouble": status == "trouble",
            "bypassed": is_zone_bypassed(zone),
            "bypass_raw": zone.bypass,
            "areas": zone.areas,
        }
