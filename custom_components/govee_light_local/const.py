"""Constants for the Govee light local integration."""

from datetime import timedelta

DOMAIN = "govee_light_local"
MANUFACTURER = "Govee"

CONF_MULTICAST_ADDRESS_DEFAULT = "239.255.255.250"
CONF_TARGET_PORT_DEFAULT = 4001
CONF_LISTENING_PORT_DEFAULT = 4002
CONF_DISCOVERY_INTERVAL_DEFAULT = 60

# BLE fallback (H6841 and others when LAN is unreachable)
CONF_BLE_FALLBACK_MAC = "ble_fallback_mac"
CONF_BLE_PREFER = "ble_prefer"
GOVEE_BLE_SERVICE_UUID = "00010203-0405-0607-0809-0a0b0c0d1910"
GOVEE_BLE_CHAR_UUID = "00010203-0405-0607-0809-0a0b0c0d2b11"

SCENE_LIBRARY_URL = "https://app2.govee.com/appsku/v1/light-effect-libraries"
SCENE_LIBRARY_APP_VERSION = "5.6.01"
SCENE_LIBRARY_CACHE_DAYS = 7

SCAN_INTERVAL = timedelta(seconds=30)
# A device is considered unavailable if we have not heard a status response
# from it for three consecutive poll cycles. This tolerates a single dropped
# UDP response plus some jitter before flapping the entity state.
DEVICE_TIMEOUT = SCAN_INTERVAL * 3
DISCOVERY_TIMEOUT = 5
# Addresses that failed to bind are retried on this cadence rather than every
# poll: the library warns on each address that still fails.
REBIND_INTERVAL = timedelta(minutes=5)

# Passed to GoveeController.cleanup(): how long the library waits for connection_lost
# before force-completing. Our own wait must exceed it, otherwise we walk away while the
# socket is still bound and the next setup fails with EADDRINUSE.
CLEANUP_TIMEOUT = 2
CLEANUP_WAIT_TIMEOUT = 3