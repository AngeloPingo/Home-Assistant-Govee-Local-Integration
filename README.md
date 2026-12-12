# Home Assistant Govee lights local (Enhanced)

HACS custom component that **replaces** the core [`govee_light_local`](https://www.home-assistant.io/integrations/govee_light_local/) integration with:

- **App scene library** effects via Govee’s per-model catalog (`set_scene_code`) — fixes broken firmware scene names on models like **H706A**.
- **BLE fallback** for **H6841** Cone Tree Lights when LAN is unreachable (via `bleak`).
- Pinned [`govee-local-api==3.3.1`](https://github.com/Galorhallen/govee-local-api).

## HACS installation

1. Add this repository as a [custom repository](https://hacs.xyz/docs/faq/custom_repositories/) in HACS (category: **Integration**).
2. Install **Govee lights local (Enhanced)**.
3. Restart Home Assistant.
4. If you already use the core integration: remove the core **Govee lights local** config entry (or rely on the custom component taking precedence after restart). Your entities keep the same `unique_id` / `entity_id` when the domain and IDs match.

Manual install: copy `custom_components/govee_light_local` into `/config/custom_components/` and restart.

## H6841 Cone Tree Lights — enable LAN Control (required)

LAN discovery will **not** work until LAN Control is on in the Govee app:

1. Phone on **2.4 GHz Wi‑Fi** (same LAN as Home Assistant).
2. Open **Govee Home** → **H6841** → device settings.
3. Turn on **LAN Control** (sometimes under Wi‑Fi / advanced).
4. Wait ~30s and restart the integration or HA core.

Official guide: [Govee WLAN / LAN Control](https://app-h5.govee.com/user-manual/wlan-guide)

### BLE fallback (optional)

If Wi‑Fi/LAN is down but the tree is paired over Bluetooth:

1. Settings → **Devices & services** → **Govee lights local (Enhanced)** → **Configure**.
2. Set **BLE fallback MAC** (from Govee app device info or a phone BLE scanner).
3. Optionally enable **Prefer BLE** for testing.

BLE supports **on/off**, **brightness**, **RGB**, and **library scenes** (same encoding as LAN). Color temperature over BLE is not supported.

## Multicast / discovery troubleshooting

| Symptom | Things to try |
|--------|----------------|
| No devices found | Confirm LAN Control on each light; same VLAN/subnet as HA |
| H706A works, H6841 missing | H6841 LAN Control off in app is the most common cause |
| Flapping unavailable | Wi‑Fi sleep / guest network isolation / multicast blocked |
| Port in use | Another instance or core integration still binding UDP 4002 — only one listener |
| Works on ethernet HA, not Wi‑Fi | AP client isolation; allow UDP **4001–4003** and multicast **239.255.255.250** |

Home Assistant must have an **enabled IPv4** adapter (Settings → System → Network).

## Effects (H706A and others)

On startup, each light loads scenes from:

`GET https://app2.govee.com/appsku/v1/light-effect-libraries?sku=<MODEL>`

Results are cached for seven days. If the catalog is empty, firmware scene names from `govee-local-api` are used.

## Development

- Based on Home Assistant core `govee_light_local` (copied and extended).
- Version: `2026.12.0` in `manifest.json`.

## License

Apache-2.0 (aligned with upstream `govee-local-api` and Home Assistant component licensing).