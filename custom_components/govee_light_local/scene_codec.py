"""Encode Govee app library scenes into ptReal frame payloads."""

from __future__ import annotations

FRAME_PAYLOAD_SIZE = 19  # 20-byte BLE/LAN frame minus XOR checksum


def scene_activation_opcode(scene_type: int, *, sku: str | None = None) -> int:
    """Third byte of the trailing ``33 05 XX <code>`` scene-select frame."""
    if sku and sku.upper() == "H6841":
        # Cone tree: simple scenes (Rainbow/Meteor) and library blobs both use 0x04
        # on LAN; 0x0a is for other sceneType-5 SKUs (e.g. H6052), not H6841.
        return 0x04
    if (scene_type & 0xFF) == 5:
        return 0x0A
    return 0x04


def scene_code_frames(
    scene_code: int,
    scene_param: bytes = b"",
    *,
    type_byte: int = 0x02,
    mode_op: int | None = None,
) -> list[bytes]:
    """Build 19-byte ptReal payloads for a Govee app scene library entry.

    The byte after ``a3 00 01 <line_count>`` is usually the scene's ``sceneType``
    from the app catalog (2 for many outdoor models, 5 for H6841 cone trees).
    govee-local-api always uses ``0x02``, which breaks most type-5 scenes.
    """
    if not 0 <= scene_code <= 0xFFFF:
        msg = f"scene_code must be between 0 and 65535: {scene_code}"
        raise ValueError(msg)

    frames: list[bytes] = []
    if scene_param:
        prefix = type_byte & 0xFF
        stream = bytearray([0xA3, 0x00, 0x01, 0x00, prefix])
        frame_count = 0
        last_index_position = 1
        for byte in scene_param:
            if len(stream) % FRAME_PAYLOAD_SIZE == 0:
                frame_count += 1
                stream.append(0xA3)
                last_index_position = len(stream)
                stream.append(frame_count)
            stream.append(byte)
        stream[last_index_position] = 0xFF
        stream[3] = frame_count + 1
        frames.extend(
            bytes(stream[offset : offset + FRAME_PAYLOAD_SIZE]).ljust(
                FRAME_PAYLOAD_SIZE, b"\x00"
            )
            for offset in range(0, len(stream), FRAME_PAYLOAD_SIZE)
        )

    if mode_op is None:
        mode_op = scene_activation_opcode(type_byte)
    activation = bytes([0x33, 0x05, mode_op & 0xFF]) + scene_code.to_bytes(2, "little")
    frames.append(activation.ljust(FRAME_PAYLOAD_SIZE, b"\x00"))
    return frames


def scene_type_byte(scene_type: int, has_param: bool) -> int:
    """Pick the framing byte for a library scene."""
    if scene_type > 0:
        return scene_type
    return 0x02 if has_param else 0x00