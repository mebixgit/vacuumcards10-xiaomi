"""Constants for the Xiaomi Robot Vacuum S10+ integration."""
from __future__ import annotations

DOMAIN = "xiaomi_s10_vacuum"
NAME = "Xiaomi Robot Vacuum S10+"

# Config entry keys
CONF_USER_ID = "user_id"
CONF_C_USER_ID = "c_user_id"
CONF_PASS_TOKEN = "pass_token"
CONF_SERVICE_TOKEN = "service_token"
CONF_SSECURITY = "ssecurity"
CONF_DEVICE_ID = "device_id"  # random client id used for the Xiaomi session
CONF_COUNTRY = "country"
CONF_DID = "did"
CONF_MODEL = "model"
CONF_MAC = "mac"
CONF_DEVICE_NAME = "device_name"

SERVERS = {
    "cn": "China",
    "de": "Europe",
    "i2": "India",
    "ru": "Russia",
    "sg": "Singapore",
    "us": "United States",
    "tw": "Taiwan",
}
DEFAULT_COUNTRY = "de"

# The S10+ (hardware B105) is built by Dreame. Other Dreame-built models with
# the same MIoT layout usually work too, so they can be selected as well.
SUPPORTED_MODELS = {
    "dreame.vacuum.r2211o": "Xiaomi Robot Vacuum S10+ (B105)",
}
MODEL_PREFIXES = ("dreame.vacuum.", "xiaomi.vacuum.")

# Xiaomi account endpoints
ACCOUNT_BASE = "https://account.xiaomi.com"
LOGIN_SID = "xiaomiio"
# Page the user opens in their browser. It shows the regular Xiaomi sign-in
# page, which offers "Sign in with Google" (and Apple / Facebook).
BROWSER_LOGIN_URL = f"{ACCOUNT_BASE}/pass/serviceLogin?sid={LOGIN_SID}&_locale=en_GB"
# After signing in, this URL returns the session JSON that the user pastes back.
BROWSER_SESSION_URL = f"{ACCOUNT_BASE}/pass/serviceLogin?sid={LOGIN_SID}&_json=true"

# Polling
SCAN_INTERVAL_SECONDS = 10
MAP_INTERVAL_ACTIVE = 15
MAP_INTERVAL_IDLE = 300

# Frontend
CARD_FILENAME = "xiaomi-vacuum-map-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILENAME}"
# Sidebar page that shows the map card without editing a dashboard
PANEL_URL_PATH = "vacuum-map"
PANEL_ELEMENT = "xiaomi-vacuum-panel"
PANEL_TITLE = "Vacuum"
PANEL_ICON = "mdi:robot-vacuum"

# ---------------------------------------------------------------------------
# MIoT layout of Dreame-built vacuums (siid, piid) / (siid, aiid)
# ---------------------------------------------------------------------------
PROP_STATE = (2, 1)
PROP_ERROR = (2, 2)
PROP_BATTERY = (3, 1)
PROP_CHARGING = (3, 2)
PROP_STATUS = (4, 1)
PROP_CLEANING_TIME = (4, 2)
PROP_CLEANED_AREA = (4, 3)
PROP_SUCTION = (4, 4)
PROP_WATER = (4, 5)
PROP_WATER_TANK = (4, 6)
PROP_TASK_STATUS = (4, 7)
PROP_CLEANING_MODE = (4, 23)
PROP_MAIN_BRUSH_HOURS = (9, 1)
PROP_MAIN_BRUSH_LEFT = (9, 2)
PROP_SIDE_BRUSH_HOURS = (10, 1)
PROP_SIDE_BRUSH_LEFT = (10, 2)
PROP_FILTER_LEFT = (11, 1)
PROP_FILTER_HOURS = (11, 2)
PROP_TOTAL_AREA = (12, 4)
PROP_MAP_DATA = (6, 1)
PROP_FRAME_INFO = (6, 2)
PROP_OBJECT_NAME = (6, 3)

POLLED_PROPS = [
    PROP_STATE,
    PROP_ERROR,
    PROP_BATTERY,
    PROP_CHARGING,
    PROP_STATUS,
    PROP_CLEANING_TIME,
    PROP_CLEANED_AREA,
    PROP_SUCTION,
    PROP_WATER,
    PROP_WATER_TANK,
    PROP_TASK_STATUS,
    PROP_CLEANING_MODE,
    PROP_MAIN_BRUSH_HOURS,
    PROP_MAIN_BRUSH_LEFT,
    PROP_SIDE_BRUSH_HOURS,
    PROP_SIDE_BRUSH_LEFT,
    PROP_FILTER_LEFT,
    PROP_FILTER_HOURS,
]

ACTION_START = (2, 1)
ACTION_PAUSE = (2, 2)
ACTION_CHARGE = (3, 1)
ACTION_START_CUSTOM = (4, 1)
ACTION_STOP = (4, 2)
ACTION_CLEAR_WARNING = (4, 3)
ACTION_REQUEST_MAP = (6, 1)
ACTION_LOCATE = (7, 1)
ACTION_RESET_MAIN_BRUSH = (9, 1)
ACTION_RESET_SIDE_BRUSH = (10, 1)
ACTION_RESET_FILTER = (11, 1)
ACTION_AUTO_EMPTY = (15, 1)

# Value of PROP_STATUS used as the first "start custom" parameter
CUSTOM_SEGMENT_CLEANING = 18
CUSTOM_ZONE_CLEANING = 19
CUSTOM_PARAMS_PIID = 10

STATE_NAMES = {
    1: "sweeping",
    2: "idle",
    3: "paused",
    4: "error",
    5: "returning",
    6: "charging",
    7: "mopping",
    8: "drying",
    9: "washing",
    10: "returning_to_wash",
    11: "building_map",
    12: "sweeping_and_mopping",
    13: "charging_completed",
    14: "upgrading",
    15: "clean_summon",
    16: "station_reset",
    22: "auto_emptying",
    23: "remote_control",
    24: "smart_charging",
    25: "second_cleaning",
    27: "spot_cleaning",
    28: "returning_auto_empty",
    29: "waiting_for_task",
    34: "emptying",
}

STATUS_NAMES = {
    0: "idle",
    1: "paused",
    2: "cleaning",
    3: "back_home",
    4: "partial_cleaning",
    5: "follow_wall",
    6: "charging",
    7: "ota",
    12: "error",
    13: "remote_control",
    14: "sleeping",
    17: "standby",
    18: "room_cleaning",
    19: "zone_cleaning",
    20: "spot_cleaning",
    21: "fast_mapping",
}

ERROR_NAMES = {
    0: "no_error",
    1: "drop",
    2: "cliff",
    3: "bumper",
    4: "gesture",
    7: "optical_flow",
    8: "dust_box_missing",
    9: "water_tank_missing",
    10: "water_tank_empty",
    11: "dust_box_full",
    12: "main_brush",
    13: "side_brush",
    14: "fan",
    15: "left_wheel_motor",
    16: "right_wheel_motor",
    20: "battery_low",
    25: "move",
    51: "filter_blocked",
    56: "laser",
    59: "no_go_zone",
    80: "robot_stuck",
    101: "bin_full",
    105: "water_tank",
    106: "dirty_water_tank",
    128: "dock_error",
    1000: "return_to_charge_failed",
}

SUCTION_LEVELS = {0: "quiet", 1: "standard", 2: "strong", 3: "turbo"}
WATER_VOLUMES = {1: "low", 2: "medium", 3: "high"}
CLEANING_MODES = {
    0: "sweeping",
    1: "mopping",
    2: "sweeping_and_mopping",
    3: "mopping_after_sweeping",
}

# States in which the robot is actively working (used for map refresh rate)
ACTIVE_STATES = {1, 5, 7, 11, 12, 15, 25, 27, 28}
