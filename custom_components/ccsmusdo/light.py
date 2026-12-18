from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import KeypadInfo, OutputInfo, PanelSnapshot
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

        sorted_outputs = sorted(
            snapshot.outputs.values(),
            key=lambda out: int(out.output_id) if out.output_id.isdigit() else 999999,
        )
        for output in sorted_outputs:
            if output.allow_manual and output.is_dimmer:
                entities.append(
                    CCSMuSDODimmerLight(coordinator, entry, output.output_id)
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


class CCSMuSDODimmerLight(
    CoordinatorEntity[CCSMuSDODataCoordinator], LightEntity
):
    """Dimbare X10-uitgang (0-22 stappen geschaald naar HA 0-255)."""

    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(
        self,
        coordinator: CCSMuSDODataCoordinator,
        entry: CCSMuSDOConfigEntry,
        output_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._output_id = output_id
        self._attr_unique_id = f"{entry.entry_id}_output_light_{output_id}"
        self._attr_device_info = coordinator.device_info

        output = self._output
        self._attr_name = output.name if output else f"Output {output_id}"

    @property
    def _output(self) -> OutputInfo | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.outputs.get(self._output_id)

    @property
    def available(self) -> bool:
        return bool(
            super().available
            and self.coordinator.connection_enabled
            and self.coordinator.last_update_success
            and self._output is not None
        )

    @property
    def is_on(self) -> bool:
        output = self._output
        return output is not None and output.x10_dim_value > 0

    @property
    def brightness(self) -> int | None:
        output = self._output
        if output is None:
            return None
        return round(output.x10_dim_value / 22 * 255)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        output = self._output
        if output is None:
            return {}
        return {
            "output_id": output.output_id,
            "x10_dim_value": output.x10_dim_value,
            "x10_house_code": output.x10_house_code,
            "x10_device_code": output.x10_device_code,
            "function": output.output_function,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        if brightness is not None:
            dim_value = max(1, min(22, round(int(brightness) / 255 * 22)))
        else:
            output = self._output
            dim_value = output.x10_dim_value if output and output.x10_dim_value > 0 else 22

        await self.coordinator.async_set_output_state(
            self._output_id,
            x10_dim_value=dim_value,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_output_state(
            self._output_id,
            x10_dim_value=0,
        )