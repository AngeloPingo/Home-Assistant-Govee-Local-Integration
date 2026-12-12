"""Govee light local."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, override

from govee_local_api import GoveeDevice, GoveeLightFeatures

from homeassistant.components.light import (
    ColorMode,
    LightEntity,
    LightEntityFeature,
    LightServiceArgument,
    filter_supported_color_modes,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import GoveeLocalApiCoordinator, GoveeLocalConfigEntry
from .scenes import LibraryScene

_LOGGER = logging.getLogger(__name__)

_NONE_SCENE = "none"


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: GoveeLocalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Govee light setup."""

    coordinator = config_entry.runtime_data

    def discovery_callback(device: GoveeDevice, is_new: bool) -> bool:
        if is_new:
            async_add_entities([GoveeLight(coordinator, device)])
        return True

    async_add_entities(
        GoveeLight(coordinator, device) for device in coordinator.devices
    )

    coordinator.set_discovery_callback(discovery_callback)


class GoveeLight(CoordinatorEntity[GoveeLocalApiCoordinator], LightEntity):
    """Govee Light."""

    _attr_translation_key = "govee_light"
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_color_modes: set[ColorMode]
    _fixed_color_mode: ColorMode | None = None
    _attr_effect_list: list[str] | None = None
    _attr_effect: str | None = None
    _attr_supported_features: LightEntityFeature = LightEntityFeature(0)
    _last_color_state: (
        tuple[
            ColorMode | str | None,
            int | None,
            tuple[int, int, int] | tuple[int | None] | None,
        ]
        | None
    ) = None

    def __init__(
        self,
        coordinator: GoveeLocalApiCoordinator,
        device: GoveeDevice,
    ) -> None:
        """Govee Light constructor."""

        super().__init__(coordinator)
        self._device = device
        self._library_scenes: dict[str, LibraryScene] = {}
        self._use_firmware_scenes = False

        self._attr_unique_id = device.fingerprint

        capabilities = device.capabilities
        color_modes = {ColorMode.ONOFF}
        if capabilities:
            if GoveeLightFeatures.COLOR_RGB & capabilities.features:
                color_modes.add(ColorMode.RGB)
            if GoveeLightFeatures.COLOR_KELVIN_TEMPERATURE & capabilities.features:
                color_modes.add(ColorMode.COLOR_TEMP)
                self._attr_max_color_temp_kelvin = device.temperature_range.max_kelvin
                self._attr_min_color_temp_kelvin = device.temperature_range.min_kelvin
            if GoveeLightFeatures.BRIGHTNESS & capabilities.features:
                color_modes.add(ColorMode.BRIGHTNESS)

            if GoveeLightFeatures.SCENES & capabilities.features:
                self._attr_supported_features = LightEntityFeature.EFFECT
                if capabilities.scenes:
                    self._use_firmware_scenes = True
                    self._attr_effect_list = [_NONE_SCENE, *capabilities.scenes.keys()]

        self._attr_supported_color_modes = filter_supported_color_modes(color_modes)
        if len(self._attr_supported_color_modes) == 1:
            self._fixed_color_mode = next(iter(self._attr_supported_color_modes))

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.fingerprint)},
            name=device.sku,
            manufacturer=MANUFACTURER,
            model_id=device.sku,
            serial_number=device.fingerprint,
        )

    @property
    @override
    def available(self) -> bool:
        """Return if the device is reachable on LAN or via BLE fallback."""
        if not super().available:
            return False
        if self.coordinator.is_lan_reachable(self._device):
            return True
        if self.coordinator.ble_fallback_mac():
            return True
        if self._device.sku.upper() == "H6841":
            return True
        return False

    @property
    @override
    def is_on(self) -> bool:
        """Return true if device is on (brightness above 0)."""
        return self._device.on

    @property
    @override
    def brightness(self) -> int:
        """Return the brightness of this light between 0..255."""
        return int((self._device.brightness / 100.0) * 255.0)

    @property
    @override
    def color_temp_kelvin(self) -> int | None:
        """Return the color temperature in Kelvin."""
        return self._device.temperature_color

    @property
    @override
    def rgb_color(self) -> tuple[int, int, int] | None:
        """Return the rgb color."""
        return self._device.rgb_color

    @property
    @override
    def color_mode(self) -> ColorMode:
        """Return the color mode."""
        if self._fixed_color_mode:
            return self._fixed_color_mode

        if (
            self._device.temperature_color is not None
            and self._device.temperature_color > 0
        ):
            return ColorMode.COLOR_TEMP
        return ColorMode.RGB

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the device on."""
        brightness_kw = kwargs.get(LightServiceArgument.BRIGHTNESS)
        effect_applied = False
        is_h6841 = self._device.sku.upper() == "H6841"

        if LightServiceArgument.EFFECT in kwargs:
            effect = kwargs[LightServiceArgument.EFFECT]
            if effect and self._attr_effect_list and effect in self._attr_effect_list:
                if effect == _NONE_SCENE:
                    self._attr_effect = None
                    await self._restore_last_color_state()
                else:
                    self._attr_effect = effect
                    self._save_last_color_state()
                    # H6841: JSON "turn" after ptReal exits scene mode → animation unchanged.
                    if is_h6841 and not self.is_on:
                        await self.coordinator.turn_on(self._device)
                        await asyncio.sleep(0.15)
                    if library_scene := self._library_scenes.get(effect):
                        await self.coordinator.set_scene_code(
                            self._device,
                            library_scene.code,
                            library_scene.param,
                            library_scene.scene_type,
                        )
                        effect_applied = True
                    elif self._use_firmware_scenes:
                        await self.coordinator.set_scene(self._device, effect)
                        effect_applied = True
                    else:
                        _LOGGER.warning(
                            "Effect %r not found in library for %s",
                            effect,
                            self._device.sku,
                        )
        elif LightServiceArgument.RGB_COLOR in kwargs:
            self._attr_color_mode = ColorMode.RGB
            self._attr_effect = None
            self._last_color_state = None
            red, green, blue = kwargs[LightServiceArgument.RGB_COLOR]
            await self.coordinator.set_rgb_color(self._device, red, green, blue)
        elif LightServiceArgument.COLOR_TEMP_KELVIN in kwargs:
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_effect = None
            self._last_color_state = None
            temperature: float = kwargs[LightServiceArgument.COLOR_TEMP_KELVIN]
            await self.coordinator.set_temperature(self._device, int(temperature))

        if effect_applied and not is_h6841:
            await asyncio.sleep(0.05)
            await self.coordinator.turn_on(self._device)

        # H6841: LAN brightness after ptReal drops scene mode → solid RGB (often red).
        if brightness_kw is not None and not (is_h6841 and effect_applied):
            brightness = int((float(brightness_kw) / 255.0) * 100.0)
            await self.coordinator.set_brightness(self._device, brightness)

        if not effect_applied and (not self.is_on or not kwargs):
            await self.coordinator.turn_on(self._device)

        self.async_write_ha_state()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the device off."""
        await self.coordinator.turn_off(self._device)
        self.async_write_ha_state()

    @override
    async def async_added_to_hass(self) -> None:
        """Register update callback when entity is added."""
        await super().async_added_to_hass()
        self._device.set_update_callback(self._update_callback)
        await self._async_load_effect_list()

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Unregister update callback when entity is removed."""
        self._device.set_update_callback(None)
        await super().async_will_remove_from_hass()

    async def _async_load_effect_list(self) -> None:
        """Load per-SKU scene library and expose as effect_list."""
        capabilities = self._device.capabilities
        if not capabilities or not (GoveeLightFeatures.SCENES & capabilities.features):
            return

        scenes = await self.coordinator.async_get_scene_library(self._device.sku)
        if scenes:
            self._library_scenes = {scene.name: scene for scene in scenes}
            self._use_firmware_scenes = False
            self._attr_effect_list = [_NONE_SCENE, *self._library_scenes.keys()]
            self._attr_supported_features = LightEntityFeature.EFFECT
            self.async_write_ha_state()
            return

        if capabilities.scenes:
            self._use_firmware_scenes = True
            self._attr_effect_list = [_NONE_SCENE, *capabilities.scenes.keys()]
            self._attr_supported_features = LightEntityFeature.EFFECT
            self.async_write_ha_state()

    @callback
    def _update_callback(self, device: GoveeDevice) -> None:
        """Handle device state updates pushed by the library."""
        self.async_write_ha_state()

    def _save_last_color_state(self) -> None:
        color_mode = self.color_mode
        self._last_color_state = (
            color_mode,
            self.brightness,
            (self.color_temp_kelvin,)
            if color_mode == ColorMode.COLOR_TEMP
            else self.rgb_color,
        )

    async def _restore_last_color_state(self) -> None:
        if self._last_color_state:
            color_mode, brightness, color = self._last_color_state
            if color:
                if color_mode == ColorMode.RGB:
                    await self.coordinator.set_rgb_color(self._device, *color)
                elif color_mode == ColorMode.COLOR_TEMP:
                    await self.coordinator.set_temperature(self._device, *color)
            if brightness:
                await self.coordinator.set_brightness(
                    self._device, int((float(brightness) / 255.0) * 100.0)
                )
        self._last_color_state = None