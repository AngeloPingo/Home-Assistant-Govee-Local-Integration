# H6841 parametric (sceneType 5) scenes — LAN status

## Symptom

Firmware-style effects (`Rainbow`, `Meteor`, `Star`, …) work over LAN with a single
`33 05 04 <sceneCode LE>` ptReal frame. Library scenes with a non-empty `scenceParam`
(e.g. `Christmas Tree`, `Classic Christmas`) often do **not** change the physical tree
even when HA reports the correct `effect` attribute.

## What we compared (Dec 2025)

| Scene | `sceneCode` | `sceneType` | `param_len` | First param bytes |
|-------|-------------|-------------|-------------|-------------------|
| Meteor | 38 | 0 | 0 | — |
| Rainbow | 36 | 0 | 0 | — |
| Christmas Tree | 19528 | 5 | 644 | `50 01 18 00 …` (includes embedded PNG) |

**Meteor ptReal (working):** one frame → `33 05 04 26 00` (+ pad + XOR).

**Christmas Tree ptReal (fixed framing):** 40 frames; first upload line
`a3 00 01 27 02 50 01 18 …` (govee2mqtt / `SetSceneCode::encode` uses **`0x02`**
after the line count, **not** catalog `sceneType` 5). Activation
`33 05 04 48 4c` (`0x4c48` = 19528).

Using `0x05` instead of `0x02` in that position was the regression introduced when
mapping catalog `sceneType` into the upload header.

References: [wez/govee2mqtt `SetSceneCode::encode`](https://github.com/wez/govee2mqtt/blob/master/src/ble.rs),
[Galorhallen/govee-local-api#370](https://github.com/Galorhallen/govee-local-api/issues/370)
(type 5 blobs are large; many SKUs need per-model prefix rules not in `model_specific_parameters.json`).

## Integration changes (`govee_light_local`)

1. **`scene_type_byte` for H6841:** always `0x02` when `scenceParam` is non-empty.
2. **H6841 LAN send:** optional two-phase ptReal (all `a3` upload frames, ~120 ms gap,
   then activation frame) when upload size > 1 frame.
3. **INFO logging:** first/last frame hex for each library scene apply.

## Still unverified tonight

Without HCI snoop from the Govee app on H6841, we cannot claim parametric LAN is fixed.
Type-5 payloads may need additional per-SKU transforms (`hex_prefix_remove` / `hex_prefix_add`
as in [justabaka/govee-lan-scene-command-generator](https://github.com/justabaka/govee-lan-scene-command-generator))
beyond the generic govee2mqtt encoder.

**Workaround:** festive rotation in HA uses only effect names shared with H706A that have
empty `scenceParam` on H6841 (see `input_select.luz_govee_festiva_efeito`).

## Local UDP probe

From the LAN (device `192.168.1.159`, command port `4003`):

```bash
python scripts/compare_ptreal_json.py   # log Meteor vs Christmas payloads
```

`scripts/ha_govee_probe.py` on the HA host exercises batch `0x04` / `0x0a` / single-frame modes
against the cached scene library.