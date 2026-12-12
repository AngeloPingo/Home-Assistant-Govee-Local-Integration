"""Bluetooth fallback transport for Govee lights (e.g. H6841)."""

from __future__ import annotations

import asyncio
import logging

from bleak import BleakClient, BleakError
from govee_local_api.message import PtRealMessage

from .scene_codec import scene_activation_opcode, scene_code_frames

from .const import GOVEE_BLE_CHAR_UUID, GOVEE_BLE_SERVICE_UUID

_LOGGER = logging.getLogger(__name__)

FRAME_PAYLOAD_SIZE = 19


def _checksum_packet(payload: bytes) -> bytes:
    """Build a 20-byte Govee BLE packet from up to 19 payload bytes."""
    padded = payload.ljust(FRAME_PAYLOAD_SIZE, b"\x00")
    return PtRealMessage._with_checksum(padded)


def encode_power(on: bool) -> bytes:
    """Power on/off BLE packet."""
    return _checksum_packet(bytes([0x33, 0x01, 0x01 if on else 0x00]))


def encode_brightness(brightness_0_255: int) -> bytes:
    """Global brightness BLE packet (0–255)."""
    level = max(0, min(255, brightness_0_255))
    return _checksum_packet(bytes([0x33, 0x04, level]))


def encode_rgb(red: int, green: int, blue: int) -> bytes:
    """RGB color BLE packet."""
    rgb = bytes(
        [0x33, 0x05, 0x02, max(0, min(255, red)), max(0, min(255, green)), max(0, min(255, blue))]
    )
    return _checksum_packet(rgb)


def encode_scene_code_packets(
    scene_code: int,
    scene_param: bytes = b"",
    *,
    type_byte: int = 0x02,
    sku: str | None = None,
    scene_type: int = 0,
) -> list[bytes]:
    """BLE frames for a Govee scene-library entry (same encoding as LAN ptReal)."""
    mode_op = scene_activation_opcode(scene_type or type_byte, sku=sku)
    frames = scene_code_frames(
        scene_code, scene_param, type_byte=type_byte, mode_op=mode_op
    )
    return [
        PtRealMessage._with_checksum(frame)  # noqa: SLF001
        for frame in frames
    ]


class GoveeBleClient:
    """Minimal Govee light BLE client."""

    def __init__(self, address: str) -> None:
        self._address = address
        self._client: BleakClient | None = None
        self._lock = asyncio.Lock()

    @property
    def address(self) -> str:
        return self._address

    async def async_send_packets(self, packets: list[bytes]) -> None:
        """Connect if needed and write one or more 20-byte frames."""
        async with self._lock:
            client = await self._async_get_client()
            for packet in packets:
                await client.write_gatt_char(
                    GOVEE_BLE_CHAR_UUID,
                    packet,
                    response=False,
                )

    async def async_turn_on(self) -> None:
        await self.async_send_packets([encode_power(True)])

    async def async_turn_off(self) -> None:
        await self.async_send_packets([encode_power(False)])

    async def async_set_brightness(self, brightness_0_255: int) -> None:
        await self.async_send_packets([encode_brightness(brightness_0_255)])

    async def async_set_rgb(self, red: int, green: int, blue: int) -> None:
        await self.async_send_packets([encode_rgb(red, green, blue)])

    async def async_set_scene_code(
        self,
        scene_code: int,
        scene_param: bytes = b"",
        *,
        type_byte: int = 0x02,
        sku: str | None = None,
        scene_type: int = 0,
    ) -> None:
        await self.async_send_packets(
            encode_scene_code_packets(
                scene_code,
                scene_param,
                type_byte=type_byte,
                sku=sku,
                scene_type=scene_type,
            )
        )

    async def async_disconnect(self) -> None:
        async with self._lock:
            if self._client and self._client.is_connected:
                await self._client.disconnect()
            self._client = None

    async def _async_get_client(self) -> BleakClient:
        if self._client and self._client.is_connected:
            return self._client
        self._client = BleakClient(
            self._address,
            services=[GOVEE_BLE_SERVICE_UUID],
        )
        try:
            await self._client.connect()
        except BleakError as err:
            _LOGGER.debug("BLE connect failed for %s: %s", self._address, err)
            raise
        return self._client


async def async_discover_govee_ble(hass, sku: str, timeout: float = 8.0) -> str | None:
    """Scan for a Govee light BLE address matching SKU (best-effort)."""
    from bleak import BleakScanner

    sku_upper = sku.upper()
    try:
        devices = await BleakScanner.discover(timeout=timeout)
    except BleakError as err:
        _LOGGER.debug("BLE discovery failed: %s", err)
        return None

    for device in devices:
        name = (device.name or "").upper()
        if sku_upper in name or "GOVEE" in name:
            return device.address
    return None