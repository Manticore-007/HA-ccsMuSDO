from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.light import (
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import KeypadInfo, PanelSnapshot
from .coordinator import CCSMuSDOConfigEntry, CCSMuSDODataCoordinator


@dataclass(frozen=True)
class _KeypadColorGroupSpec:
    suffix: str
    label: str
    attr_name: str
    client_kwarg: str


KEYPAD_COLOR_GROUPS: tuple[_KeypadColorGroupSpec, ...] = (
    _KeypadColorGroupSpec(
        suffix="key_active",
        label="Key Active",
        attr_name="color_key_active",
        client_kwarg="color_key_active",
    ),
    _KeypadColorGroupSpec(
        suffix="key_deactive",
        label="Key Deactive",
        attr_name="color_key_deactive",
        client_kwarg="color_key_deactive",
    ),
    _KeypadColorGroupSpec(
        suffix="amb_active",
        label="Ambient Active",
        attr_name="color_amb_active",
        client_kwarg="color_amb_active",
    ),
    _KeypadColorGroupSpec(
        suffix="amb_deactive",
        label="Ambient Deactive",
        attr_name="color_amb_deactive",
        client_kwarg="color_amb_deactive",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CCSMuSDOConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    snapshot: PanelSnapshot | None = coordinator.data
    entities: list[LightEntity] = []

    if snapshot:
        sorted_keypads = sorted(
            snapshot.keypads.keys(),
            key=lambda item: int(item) if item.isdigit() else 999999,
        )
        for keypad_id in sorted_keypads:
            for spec in KEYPAD_COLOR_GROUPS:
                entities.append(
                    CCSMuSDOKeypadLight(coordinator, entry, keypad_id, spec)
                )

    async_add_entities(entities)


class CCSMuSDOKeypadLight(
    CoordinatorEntity[CCSMuSDODataCoordinator], LightEntity
):
    """RGB light entity for a keypad LED color group."""

    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        keypad_id: str,
        spec: _KeypadColorGroupSpec,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._keypad_id = keypad_id
        self._spec = spec
        self._attr_unique_id = f"{entry.entry_id}_keypad_{keypad_id}_{spec.suffix}"
        self._attr_device_info = coordinator.device_info

        keypad = self._keypad
        base_name = keypad.name if keypad else f"Keypad {keypad_id}"
        self._attr_name = f"{base_name} {spec.label}"

    @property
    def _keypad(self) -> KeypadInfo | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.keypads.get(self._keypad_id)

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.last_update_success
            and self._keypad is not None
        )

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        keypad = self._keypad
        if keypad is None:
            return None
        value = getattr(keypad, self._spec.attr_name, None)
        if isinstance(value, tuple) and len(value) == 3:
            return (int(value[0]), int(value[1]), int(value[2]))
        return None

    @property
    def is_on(self) -> bool:
        rgb = self.rgb_color
        return rgb is not None and any(channel > 0 for channel in rgb)

    async def async_turn_on(self, **kwargs: Any) -> None:
        rgb = kwargs.get(ATTR_RGB_COLOR)
        if rgb is not None:
            target_rgb = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        else:
            current = self.rgb_color
            if current and any(ch > 0 for ch in current):
                target_rgb = current
            else:
                target_rgb = (255, 255, 255)

        await self.coordinator.async_set_keypad_rgb(
            keypad_id=self._keypad_id,
            channel_key=self._spec.client_kwarg,
            rgb=target_rgb,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_keypad_rgb(
            keypad_id=self._keypad_id,
            channel_key=self._spec.client_kwarg,
            rgb=(0, 0, 0),
        )