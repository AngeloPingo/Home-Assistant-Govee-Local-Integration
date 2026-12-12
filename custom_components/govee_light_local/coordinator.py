"""Coordinator for Govee light local."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging
from typing import override

from govee_local_api import GoveeController, GoveeDevice, GoveeLightFeatures
from govee_local_api.message import PtRealMessage

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .ble import GoveeBleClient, async_discover_govee_ble
from .const import (
    CLEANUP_TIMEOUT,
    CLEANUP_WAIT_TIMEOUT,
    CONF_BLE_FALLBACK_MAC,
    CONF_BLE_PREFER,
    CONF_DISCOVERY_INTERVAL_DEFAULT,
    CONF_LISTENING_PORT_DEFAULT,
    CONF_MULTICAST_ADDRESS_DEFAULT,
    CONF_TARGET_PORT_DEFAULT,
    DEVICE_TIMEOUT,
    DOMAIN,
    SCAN_INTERVAL,
)
from .scene_codec import (
    prepare_scene_param,
    scene_activation_opcode,
    scene_code_frames,
    scene_type_byte,
)
from .scenes import LibraryScene, SceneLibraryCache

_LOGGER = logging.getLogger(__name__)

type GoveeLocalConfigEntry = ConfigEntry[GoveeLocalApiCoordinator]


def log_bound_addresses(controller: GoveeController) -> None:
    """Log the addresses and networks the controller is bound to."""

    _LOGGER.debug(
        "Listening on port %d: %s",
        CONF_LISTENING_PORT_DEFAULT,
        ", ".join(
            f"{address} ({network})" if network else f"{address} (no network mask)"
            for address, network in zip(
                controller.listening_addresses, controller.networks, strict=True
            )
        ),
    )

    for address, error in controller.bind_failures:
        _LOGGER.debug("Not listening on %s: %s", address, error.strerror or error)


async def async_cleanup_controller(controller: GoveeController) -> None:
    """Close the controller's sockets and wait for the listening port to be released."""

    cleanup_complete = controller.cleanup(timeout=CLEANUP_TIMEOUT)
    try:
        async with asyncio.timeout(CLEANUP_WAIT_TIMEOUT):
            await cleanup_complete.wait()
    except TimeoutError:
        _LOGGER.warning(
            "Timed out waiting for port %d to be released", CONF_LISTENING_PORT_DEFAULT
        )


class GoveeLocalApiCoordinator(DataUpdateCoordinator[list[GoveeDevice]]):
    """Govee light local coordinator."""

    config_entry: GoveeLocalConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: GoveeLocalConfigEntry,
        listening_addresses: list[str],
    ) -> None:
        """Initialize my coordinator."""
        super().__init__(
            hass=hass,
            logger=_LOGGER,
            config_entry=config_entry,
            name="GoveeLightLocalApi",
            update_interval=SCAN_INTERVAL,
        )

        self._controller = GoveeController(
            loop=hass.loop,
            logger=_LOGGER,
            listening_addresses=listening_addresses,
            broadcast_address=CONF_MULTICAST_ADDRESS_DEFAULT,
            broadcast_port=CONF_TARGET_PORT_DEFAULT,
            listening_port=CONF_LISTENING_PORT_DEFAULT,
            discovery_enabled=True,
            discovery_interval=CONF_DISCOVERY_INTERVAL_DEFAULT,
            update_enabled=False,
        )
        self._rebind_lock = asyncio.Lock()
        self._scene_library = SceneLibraryCache(hass)
        self._ble_clients: dict[str, GoveeBleClient] = {}
        self._ble_discovered_mac: str | None = None

    async def start(self) -> None:
        """Start the Govee coordinator."""

        await self._controller.start(require_all=False)
        self._controller.send_update_message()
        log_bound_addresses(self._controller)

    @callback
    def set_discovery_callback(
        self, discovery_callback: Callable[[GoveeDevice, bool], bool]
    ) -> None:
        """Set discovery callback for automatic Govee light discovery."""

        self._controller.set_device_discovered_callback(discovery_callback)

    async def async_cleanup(self) -> None:
        """Stop the controller and wait for its sockets to close."""

        await self.async_wait_rebind()
        await async_cleanup_controller(self._controller)
        for client in self._ble_clients.values():
            await client.async_disconnect()
        self._ble_clients.clear()

    def is_lan_reachable(self, device: GoveeDevice) -> bool:
        """True if the device has responded on LAN recently."""
        return dt_util.utcnow() - device.lastseen < DEVICE_TIMEOUT

    def ble_fallback_mac(self) -> str | None:
        """Configured BLE MAC for fallback (options)."""
        return self.config_entry.options.get(CONF_BLE_FALLBACK_MAC)

    def prefer_ble(self) -> bool:
        """When True, use BLE even if LAN is reachable (H6841 testing)."""
        return bool(self.config_entry.options.get(CONF_BLE_PREFER))

    async def async_resolve_ble_address(self, device: GoveeDevice) -> str | None:
        """Return a BLE address for LAN fallback, if configured or discovered."""
        configured = self.ble_fallback_mac()
        if configured:
            return configured
        if device.sku.upper() != "H6841":
            return None
        if self._ble_discovered_mac:
            return self._ble_discovered_mac
        mac = await async_discover_govee_ble(self.hass, device.sku)
        if mac:
            self._ble_discovered_mac = mac
            _LOGGER.info(
                "Discovered BLE address %s for %s (%s)",
                mac,
                device.sku,
                device.fingerprint,
            )
        return mac

    async def should_use_ble(self, device: GoveeDevice) -> bool:
        """Prefer LAN unless configured otherwise or LAN is down with BLE available."""
        if self.prefer_ble():
            mac = await self.async_resolve_ble_address(device)
            return mac is not None
        if self.is_lan_reachable(device):
            return False
        mac = await self.async_resolve_ble_address(device)
        return mac is not None

    async def _async_get_ble_client(self, address: str) -> GoveeBleClient:
        client = self._ble_clients.get(address)
        if client is None:
            client = GoveeBleClient(address)
            self._ble_clients[address] = client
        return client

    async def async_get_scene_library(self, sku: str) -> list[LibraryScene]:
        """Fetch (cached) Govee app scene library for a model."""
        return await self._scene_library.async_get_scenes(sku)

    async def turn_on(self, device: GoveeDevice) -> None:
        """Turn on the light."""
        if await self.should_use_ble(device):
            mac = await self.async_resolve_ble_address(device)
            assert mac is not None
            await (await self._async_get_ble_client(mac)).async_turn_on()
            return
        await device.turn_on()

    async def turn_off(self, device: GoveeDevice) -> None:
        """Turn off the light."""
        if await self.should_use_ble(device):
            mac = await self.async_resolve_ble_address(device)
            assert mac is not None
            await (await self._async_get_ble_client(mac)).async_turn_off()
            return
        await device.turn_off()

    async def set_brightness(self, device: GoveeDevice, brightness: int) -> None:
        """Set light brightness (LAN 0–100 %)."""
        if await self.should_use_ble(device):
            mac = await self.async_resolve_ble_address(device)
            assert mac is not None
            ha_brightness = int((float(brightness) / 100.0) * 255.0)
            await (await self._async_get_ble_client(mac)).async_set_brightness(
                ha_brightness
            )
            return
        await device.set_brightness(brightness)

    async def set_rgb_color(
        self, device: GoveeDevice, red: int, green: int, blue: int
    ) -> None:
        """Set light RGB color."""
        if await self.should_use_ble(device):
            mac = await self.async_resolve_ble_address(device)
            assert mac is not None
            await (await self._async_get_ble_client(mac)).async_set_rgb(red, green, blue)
            return
        await device.set_rgb_color(red, green, blue)

    async def set_temperature(self, device: GoveeDevice, temperature: int) -> None:
        """Set light color in kelvin."""
        if await self.should_use_ble(device):
            _LOGGER.warning(
                "Color temperature over BLE is not supported for %s; use RGB instead",
                device.sku,
            )
            return
        await device.set_temperature(temperature)

    async def set_scene(self, device: GoveeDevice, scene: str) -> None:
        """Set firmware scene by name."""
        if await self.should_use_ble(device):
            _LOGGER.warning(
                "Firmware scene %r over BLE is not supported for %s",
                scene,
                device.sku,
            )
            return
        await device.set_scene(scene)

    async def set_scene_code(
        self,
        device: GoveeDevice,
        scene_code: int,
        scene_param: bytes = b"",
        scene_type: int = 0,
    ) -> None:
        """Set scene from Govee app library."""
        scene_param = prepare_scene_param(
            scene_param, sku=device.sku, scene_type=scene_type
        )
        type_byte = scene_type_byte(
            scene_type, bool(scene_param), sku=device.sku
        )
        if await self.should_use_ble(device):
            mac = await self.async_resolve_ble_address(device)
            assert mac is not None
            await (await self._async_get_ble_client(mac)).async_set_scene_code(
                scene_code,
                scene_param,
                type_byte=type_byte,
                sku=device.sku,
                scene_type=scene_type,
            )
            return
        if (
            not device.capabilities
            or device.capabilities.features & GoveeLightFeatures.SCENES == 0
        ):
            _LOGGER.warning("Scenes are not supported by device %s", device.sku)
            return
        mode_op = scene_activation_opcode(scene_type, sku=device.sku)
        frames = scene_code_frames(
            scene_code,
            scene_param,
            type_byte=type_byte,
            mode_op=mode_op,
        )
        is_h6841 = device.sku.upper() == "H6841"
        _LOGGER.info(
            "Library scene on %s: code=%s scene_type=%s type_byte=0x%02x mode_op=0x%02x "
            "param_len=%d frames=%d first=%s last=%s",
            device.sku,
            scene_code,
            scene_type,
            type_byte,
            mode_op,
            len(scene_param),
            len(frames),
            frames[0].hex() if frames else "",
            frames[-1].hex() if frames else "",
        )
        # H6841 parametric: all a3 lines + activation in one ptReal, or upload then
        # activate after a short gap if the device dropped combined batches.
        if is_h6841 and len(frames) > 1:
            upload, activation = frames[:-1], [frames[-1]]
            self._controller._send_message(PtRealMessage(upload), device)  # noqa: SLF001
            await asyncio.sleep(0.12)
            self._controller._send_message(PtRealMessage(activation), device)  # noqa: SLF001
            return
        self._controller._send_message(PtRealMessage(frames), device)  # noqa: SLF001

    @property
    def devices(self) -> list[GoveeDevice]:
        """Return a list of discovered Govee devices."""

        return self._controller.devices

    async def async_rebind_failed_addresses(self, _now: datetime) -> None:
        """Retry the addresses that did not bind."""
        async with self._rebind_lock:
            if not self._controller.bind_failures or not self._controller.protocols:
                return
            if await self._controller.rebind_failed():
                log_bound_addresses(self._controller)

    async def async_wait_rebind(self) -> None:
        """Wait for an in-flight rebind to finish."""
        async with self._rebind_lock:
            pass

    @override
    async def _async_update_data(self) -> list[GoveeDevice]:
        if not self._controller.protocols:
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="no_live_endpoints"
            )
        self._controller.send_update_message()
        return self.devices