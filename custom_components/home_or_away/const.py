"""Constants for Home Or Away."""

DOMAIN = "home_or_away"

CONF_DOOR = "door_sensor"
CONF_LOCK = "lock"
CONF_BEACON = "beacon_uuid"
CONF_WIFI = "wifi_entity"
CONF_SSID = "ssid"
CONF_TRACKER = "phone_tracker"
CONF_ZONE = "zone"
CONF_NOTIFY = "notify_service"
CONF_WINDOW = "leave_window"
CONF_BLE_TIMEOUT = "ble_timeout"
CONF_MIN_RSSI = "min_rssi"
CONF_DRY_RUN = "dry_run"
CONF_TRANSMITTER = "control_transmitter"
CONF_VERBOSE = "verbose"
CONF_UNLOCK = "unlock_when_home"

EVENT_UNLOCK = f"{DOMAIN}_unlock"

DEFAULTS = {
    CONF_WINDOW: 180,
    CONF_BLE_TIMEOUT: 60,
    CONF_MIN_RSSI: -100,
    CONF_DRY_RUN: True,
    CONF_TRANSMITTER: False,
    CONF_VERBOSE: False,
    CONF_UNLOCK: False,
}
