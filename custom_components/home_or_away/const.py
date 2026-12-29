"""Constants for Home Or Away."""

DOMAIN = "home_or_away"

CONF_NAME = "name"
CONF_USER = "user_id"
SUBENTRY_PERSON = "person"
CONF_DOOR = "door_sensor"
CONF_LOCK = "lock"
CONF_BEACON = "beacon_uuid"
CONF_WIFI = "wifi_entity"
CONF_SSID = "ssid"
CONF_TRACKER = "phone_tracker"
CONF_ZONE = "zone"
CONF_NOTIFY = "notify_service"
CONF_DOOR_WATCH = "door_watch"
CONF_DOOR_SILENCE = "door_silence"
CONF_SILENCE = "silence"
CONF_WIFI_SILENCE = "wifi_silence"
CONF_MIN_AWAY = "min_away"
CONF_DOOR_MEMORY = "door_memory"
CONF_AWAY_AFTER = "away_after"
CONF_HOME_HOLD = "home_hold"
CONF_ZONE_DELAY = "zone_delay"
CONF_MIN_RSSI = "min_rssi"
CONF_DRY_RUN = "dry_run"
CONF_TRANSMITTER = "control_transmitter"
CONF_VERBOSE = "verbose"
CONF_UNLOCK = "unlock_when_home"

EVENT_UNLOCK = f"{DOMAIN}_unlock"
EVENT_CHANGED = f"{DOMAIN}_changed"
EVENT_NOTE = f"{DOMAIN}_note"

DEFAULTS = {
    CONF_DOOR_WATCH: 60,
    CONF_DOOR_SILENCE: 10,
    CONF_SILENCE: 120,
    CONF_WIFI_SILENCE: 30,
    CONF_MIN_AWAY: 30,
    CONF_DOOR_MEMORY: 300,
    CONF_AWAY_AFTER: 600,
    CONF_HOME_HOLD: 60,
    CONF_ZONE_DELAY: 60,
    CONF_MIN_RSSI: -100,
    CONF_DRY_RUN: True,
    CONF_TRANSMITTER: False,
    CONF_VERBOSE: False,
    CONF_UNLOCK: False,
}
