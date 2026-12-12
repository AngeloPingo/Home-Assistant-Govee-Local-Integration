#!/usr/bin/env python3
"""Log ptReal JSON for Meteor (working) vs Christmas Tree (parametric) on H6841."""
from __future__ import annotations

import base64
import json
import math
import sys
from pathlib import Path

# Import scene_codec without loading HA (direct file load)
_ROOT = Path(__file__).resolve().parents[1]
_CODEC = _ROOT / "custom_components" / "govee_light_local" / "scene_codec.py"
_ns: dict = {}
exec(_CODEC.read_text(encoding="utf-8"), _ns)  # noqa: S102
prepare_scene_param = _ns["prepare_scene_param"]
scene_code_frames = _ns["scene_code_frames"]
scene_type_byte = _ns["scene_type_byte"]
scene_activation_opcode = _ns["scene_activation_opcode"]

SKU = "H6841"


def checksum(payload: bytes) -> bytes:
    xor = 0
    for b in payload:
        xor ^= b
    return payload + bytes([xor])


def pt_real_json(frames: list[bytes]) -> dict:
    cmds = [
        base64.b64encode(checksum(f.ljust(19, b"\x00"))).decode("ascii")
        for f in frames
    ]
    return {"msg": {"cmd": "ptReal", "data": {"command": cmds}}}


def legacy_type5_frames(param: bytes, scene_type: int, code: int, mode_op: int) -> list[bytes]:
    """Encoding used before H6841 fix (sceneType as line prefix byte)."""
    num_bytes = len(param) + 3
    num_commands = math.ceil(num_bytes / 17)
    inner = bytes([1, num_commands, scene_type]) + param
    out: list[bytes] = []
    for i in range(num_commands):
        idx = 0xFF if i == num_commands - 1 else i
        chunk = inner[i * 17 : (i + 1) * 17]
        out.append(b"\xa3" + bytes([idx]) + chunk)
    out.append(
        bytes([0x33, 0x05, mode_op]) + code.to_bytes(2, "little") + b"\x00" * 14
    )
    return out


def load_scenes() -> dict[str, tuple[int, int, bytes]]:
    import urllib.request

    cache = Path("/config/.storage/govee_light_local.scene_library")
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        out: dict[str, tuple[int, int, bytes]] = {}
        for scene in data["data"]["H6841"]["scenes"]:
            out[scene["name"]] = (
                int(scene["code"]),
                int(scene.get("scene_type", 0)),
                base64.b64decode(scene.get("param_b64") or ""),
            )
        return out

    url = "https://app2.govee.com/appsku/v1/light-effect-libraries?sku=H6841"
    req = urllib.request.Request(
        url, headers={"AppVersion": "5.6.01", "User-Agent": "compare_ptreal_json"}
    )
    payload = json.loads(urllib.request.urlopen(req, timeout=30).read())
    out = {}
    for cat in payload["data"]["categories"]:
        for sc in cat["scenes"]:
            name = sc["sceneName"]
            eff = sc["lightEffects"][0]
            out[name] = (
                int(eff["sceneCode"]),
                int(eff.get("sceneType") or 0),
                base64.b64decode(eff.get("scenceParam") or ""),
            )
    return out


def build(name: str, scenes: dict[str, tuple[int, int, bytes]]) -> None:
    code, scene_type, raw = scenes[name]
    param = prepare_scene_param(raw, sku=SKU, scene_type=scene_type)
    tb = scene_type_byte(scene_type, bool(param), sku=SKU)
    mode = scene_activation_opcode(scene_type, sku=SKU)
    frames = scene_code_frames(code, param, type_byte=tb, mode_op=mode)
    fixed = pt_real_json(frames)
    legacy = pt_real_json(
        legacy_type5_frames(raw, scene_type, code, mode)
        if param
        else frames
    )
    print(f"=== {name} code={code} scene_type={scene_type} param_len={len(raw)} ===")
    print(f"type_byte=0x{tb:02x} mode_op=0x{mode:02x} frames={len(frames)}")
    print(f"fixed first frame (19b): {frames[0].hex()}")
    print(f"activation: {frames[-1].hex()}")
    print("ptReal JSON (fixed, truncated commands):")
    trimmed = json.loads(json.dumps(fixed))
    for i, cmd in enumerate(trimmed["msg"]["data"]["command"]):
        trimmed["msg"]["data"]["command"][i] = cmd[:24] + "…"
    print(json.dumps(trimmed, indent=2))
    if param:
        print("legacy first frame hex:", legacy_type5_frames(raw, scene_type, code, mode)[0].hex())


def main() -> None:
    scenes = load_scenes()
    for name in ("Meteor", "Rainbow", "Christmas Tree"):
        if name in scenes:
            build(name, scenes)


if __name__ == "__main__":
    main()