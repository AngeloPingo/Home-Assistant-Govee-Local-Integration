#!/usr/bin/env python3
"""Compare scene encoding for H6841 library scenes."""
import base64
import json
import sys
import urllib.request

sys.path.insert(0, ".")
from custom_components.govee_light_local.scene_codec import scene_code_frames, scene_type_byte

SCENE_LIBRARY_URL = "https://app2.govee.com/appsku/v1/light-effect-libraries?sku=H6841"


def dump(name: str, code: int, st: int, param_b64: str = "") -> None:
    param = base64.b64decode(param_b64) if param_b64 else b""
    tb = scene_type_byte(st, bool(param))
    frames = scene_code_frames(code, param, type_byte=tb)
    prefix = param[:6].hex() if param else ""
    print(
        f"=== {name} code={code} type={st} type_byte=0x{tb:02x} "
        f"frames={len(frames)} param_len={len(param)} param_prefix={prefix}"
    )
    for i, frame in enumerate(frames[:3]):
        print(f"  {i}: {frame.hex()}")
    if len(frames) > 3:
        print(f"  ... ({len(frames) - 4} more) ...")
        print(f"  {len(frames) - 1}: {frames[-1].hex()}")


def main() -> None:
    dump("Rainbow", 36, 0)
    dump("Meteor", 38, 0)

    req = urllib.request.Request(
        SCENE_LIBRARY_URL,
        headers={"AppVersion": "5.6.01", "User-Agent": "dump_h6841_scenes"},
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        data = json.load(response)

    wants = [
        "Christmas Tree",
        "Santa Claus",
        "Classic Christmas",
        "Christmas",
        "Meteor Fall",
    ]
    for want in wants:
        for category in data["data"]["categories"]:
            for scene in category["scenes"]:
                if scene["sceneName"] != want:
                    continue
                effect = scene["lightEffects"][0]
                dump(
                    want,
                    effect["sceneCode"],
                    effect["sceneType"],
                    effect.get("scenceParam", ""),
                )


if __name__ == "__main__":
    main()