"""Constants for Dreame wet & dry vacuum integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DOMAIN = "dreame_wet_dry_vacuum"
MANUFACTURER = "Dreame"
MODEL = "H14 Pro"

# API
EU_BASE_URL = "https://eu.iot.dreame.tech:13267"
CN_BASE_URL = "https://cn.iot.dreame.tech:13267"

# DREAME_BASIC_AUTH = base64("dreame_appv1:AP^dv@z@SQYVxN88") — app client credentials
DREAME_BASIC_AUTH = "Basic ZHJlYW1lX2FwcHYxOkFQXmR2QHpAU1FZVnhOODg="
DREAME_TENANT_ID = "000000"
DREAME_PASSWORD_SALT = "RAylYC%fmSKp7%Tq"
DREAME_RLC_KEY = b"EETjszu*XI5znHsI"
DREAME_IOT_PREFIX = "10000"

ENDPOINTS = {
    "token": "/dreame-auth/oauth/token",
    "device_list": "/dreame-user-iot/iotuserbind/device/listV2",
    "send_command": "/dreame-iot-com-{prefix}/device/sendCommand",
    # Reads the cloud-cached property values by key ("siid.piid"). Works on this
    # model where the realtime get_properties RPC returns null. Verified live.
    "status_props": "/dreame-user-iot/iotstatus/props",
}

# Device status codes for the H14 Pro (model dreame.hold.w2306e).
# Source: official Dreame keyDefine file, property 2.1.
# This mirrors the `latestStatus` field returned by device/listV2.
DEVICE_STATUS = {
    1: "Washing",
    2: "Offline",
    3: "Standby",
    4: "Charging",
    5: "Self-cleaning",
    6: "Self-drying",
    7: "Sleeping",
    8: "Vacuuming",
    9: "Adding clean water",
    10: "Washing paused",
    11: "Self-cleaning paused",
    12: "Self-drying paused",
    13: "OTA upgrade",
    14: "Voice package upgrade",
    15: "Charging complete",
    # Codes 16-22 are all labelled as washing in the original dictionary,
    # while observed values distinguish specific operating modes.
    16: "Washing — Auto mode",
    17: "Washing — Ultra mode",
    18: "Washing — Suction mode",
    19: "Washing",
    20: "Washing",
    21: "Washing",
    22: "Washing",
    23: "Self-drying",
    24: "Self-drying",
    25: "Self-drying",
    26: "Self-cleaning",
    27: "Self-cleaning",
    28: "Self-cleaning",
    29: "Convenient mode paused",
}

# Status enum names decoded from the official app plugin (index.android.bundle):
# StandBy:3 Charging:4 SelfCleaning:5 SelfDrying:6 Sleeping:7 Convenient:8
# AddWater:9 WashingPause:10 CleaningPause:11 DryingPause:12 OTAUpgrading:13
# ... SelfDrying_Quite:25 SelfCleaning_Fast:26 SelfCleaning_Deep:27
# SelfCleaning_Smart:28 ConvenientPause:29

# Coarse activity grouping (useful for automations / binary states)
STATUS_GROUP = {
    1: "mopping", 16: "mopping", 17: "mopping", 18: "mopping",
    19: "mopping", 20: "mopping", 21: "mopping", 22: "mopping",
    8: "vacuuming",
    3: "idle", 7: "idle",
    4: "charging", 15: "charging",
    5: "self_cleaning", 11: "self_cleaning", 26: "self_cleaning",
    27: "self_cleaning", 28: "self_cleaning",
    6: "drying", 12: "drying", 23: "drying", 24: "drying", 25: "drying",
    9: "filling_water",
    10: "paused", 29: "paused",
    13: "updating", 14: "updating",
    2: "offline",
}

# Property siid/piid known for this model
PROP_STATUS = (2, 1)  # device status (matches latestStatus)

# Known MQTT properties for the H14 Pro, discovered by live capture.
# (siid, piid): metadata for entity creation and value decoding.
# Confidence: HIGH for status/battery/progress; the rest are exposed raw.
# Meta schema per property:
#   key, name, icon, unit, device_class ("battery"|"duration"|"timestamp")
#   enum=True            -> map int via DEVICE_STATUS
#   options={int: key}   -> enum sensor; keys are translated via the "state" section
#   list_scalar=True     -> value arrives as a list; use first element
#   timestamp=True       -> value is a Unix epoch (seconds)
#   diagnostic=True      -> entity category Diagnostic
#   disabled_by_default=True -> disabled in the entity registry on new installs
# Names are kept in English in source; UI localization is handled by translations.
# Dreame's SIID/PIID mapping is authoritative; see debug/dumps/DECODED_SPEC.md.
# "name" is a source-code fallback; UI names use translation_key = "key"
# (the "entity" section of translations/en.json and other locale files).
KNOWN_MQTT_PROPS: dict[tuple[int, int], dict] = {
    # --- Service principal (SIID 1) ---
    (2, 1): {"key": "status", "name": "Status", "enum": True, "icon": "mdi:robot-vacuum-variant"},
    (3, 1): {"key": "battery", "name": "Battery", "unit": "%", "device_class": "battery"},
    (1, 28): {"key": "work_mode", "name": "Work mode", "icon": "mdi:state-machine", "diagnostic": True, "disabled_by_default": True},
    (1, 29): {"key": "level_washing", "name": "Washing level", "icon": "mdi:water-percent", "state_class": "measurement"},
    (1, 30): {"key": "level_drying", "name": "Drying level", "icon": "mdi:hair-dryer", "state_class": "measurement"},
    # Minutes: the app shows PropTotalTime / 60 as hours (same as the H15).
    (1, 53): {"key": "total_time", "name": "Total runtime", "unit": "min", "device_class": "duration", "icon": "mdi:timer-cog", "diagnostic": True},
    (1, 54): {"key": "total_clean_count", "name": "Total clean count", "icon": "mdi:counter", "state_class": "total_increasing"},
    (1, 55): {"key": "start_time", "name": "History start", "device_class": "timestamp", "timestamp": True, "icon": "mdi:clock-start", "diagnostic": True, "disabled_by_default": True},
    (1, 56): {"key": "total_time_self_dry", "name": "Last drying cycle duration", "unit": "s", "device_class": "duration", "icon": "mdi:timer-sand", "diagnostic": True, "disabled_by_default": True},
    (1, 57): {"key": "total_time_self_clean", "name": "Last self-clean cycle duration", "unit": "s", "device_class": "duration", "icon": "mdi:timer-sand", "diagnostic": True, "disabled_by_default": True},
    # Cleaning-history fields observed through the cloud API.
    (1, 47): {"key": "last_clean_time", "name": "Last clean", "device_class": "timestamp", "timestamp": True, "icon": "mdi:clock-check"},
    (1, 64): {"key": "last_clean_duration", "name": "Last clean duration", "unit": "s", "device_class": "duration", "icon": "mdi:timer"},
    (1, 49): {"key": "clean_count_2", "name": "Clean counter (alt.)", "icon": "mdi:counter", "state_class": "total_increasing", "diagnostic": True, "disabled_by_default": True},
    (1, 68): {"key": "last_vacuum_duration", "name": "Last vacuum duration", "unit": "s", "device_class": "duration", "diagnostic": True, "disabled_by_default": True},
    (1, 69): {"key": "last_mop_duration", "name": "Last mop duration", "unit": "s", "device_class": "duration", "diagnostic": True, "disabled_by_default": True},
    # Consumable raw values are remaining minutes. Dedicated consumable sensors
    # expose hours/percentage; optional "max" properties are handled separately.
    (6, 7): {"key": "front_brush_left", "name": "Front roller brush — minutes left", "unit": "min", "icon": "mdi:rotate-right", "diagnostic": True, "disabled_by_default": True},
    (19, 3): {"key": "filter_left", "name": "Filter — minutes left", "unit": "min", "icon": "mdi:air-filter", "diagnostic": True, "disabled_by_default": True},
    # Detergent dosing mode (verified in the app: 2 = smart dosing,
    # 3 = powerful stain removal). Labels come from the "state" translations.
    (1, 67): {"key": "detergent_fav", "name": "Detergent dosing mode", "icon": "mdi:bottle-tonic-plus", "diagnostic": True,
              "options": {2: "smart", 3: "powerful"}},
    # Warning/error properties (SIID 4).
    (4, 1): {"key": "warn", "name": "Warnings", "icon": "mdi:alert", "bitmask": True, "decode": "warn", "diagnostic": True},
    (4, 2): {"key": "error", "name": "Error codes", "icon": "mdi:alert-circle", "bitmask": True, "decode": "error", "diagnostic": True},
    (4, 3): {"key": "warn_push", "name": "Push notification (raw)", "icon": "mdi:bell-alert", "bitmask": True, "diagnostic": True, "disabled_by_default": True},
}

# Consumable sensors.
# The "left" value is remaining minutes. Hours are derived as left / 60.
# If a device exposes the "max" property it is used for percentage; otherwise
# full_life_min is used as a documented fallback.
CONSUMABLE_SENSORS: list[dict] = [
    {"key": "front_brush", "name": "Front roller brush", "left": "6.7", "max": "6.6",
     "full_life_min": 3600, "icon": "mdi:rotate-right"},
    # Rear brush: H15 Pro Heat and H14 Dual (second roller reported as 7.7).
    # The H14 Pro has a single roller (isDoubleBrush: false), where 7.x only
    # mirrors 6.x, so its sensor setup skips it (H14_SKIPPED_CONSUMABLES).
    {"key": "back_brush", "name": "Back roller brush", "left": "7.7", "max": "7.6",
     "full_life_min": 3600, "icon": "mdi:rotate-right"},
    {"key": "filter", "name": "Filter", "left": "19.3", "max": "19.2",
     "full_life_min": 3600, "icon": "mdi:air-filter"},
]

# Cleaning solution of the H15 Pro FoamWash, in minutes: 1165 of 1200 matched the
# app's 97 % and 19 h (issue #19). No default life: without 17.9, no percentage.
H15_FOAMWASH_DETERGENT = {
    "key": "detergent", "name": "Detergent", "left": "17.10", "max": "17.9",
    "full_life_min": 0, "icon": "mdi:bottle-tonic-outline",
}

# Applies to the H14 Pro only: the H14 Dual has a real second roller (7.7).
H14_SKIPPED_CONSUMABLES: frozenset[str] = frozenset({"back_brush"})

# Query the optional maximum-life keys as well. If the device exposes them,
# percentage calculations automatically use the real device value.
CONSUMABLE_MAX_KEYS: list[str] = [c["max"] for c in CONSUMABLE_SENSORS]

# ---------------------------------------------------------------------------
# Warning / error bitfield decoding
# ---------------------------------------------------------------------------
WARN_DECODE: list[tuple[int, int, dict[int, str]]] = [
    (0, 1, {1: "Clean water tank empty"}),
    (1, 1, {1: "Detergent empty"}),
    (1, 3, {1: "Brush/tube dirty — run self-cleaning",
            2: "Brush/tube dirty — run self-cleaning",
            3: "Brush/tube dirty — run self-cleaning"}),
    (2, 1, {}), (1, 1, {}), (1, 1, {}), (1, 1, {}),
    (1, 1, {1: "Dirty water tank needs cleaning after self-cleaning"}),  # bit 8
    (1, 1, {}), (1, 1, {}), (1, 1, {}), (1, 1, {}), (1, 1, {}), (1, 1, {}), (1, 1, {}),
    (1, 1, {1: "Station water supply low"}),   # bit 16
    (1, 1, {1: "Station filter needs replacement"}),  # bit 17
]
ERROR_DECODE: list[tuple[int, int, dict[int, str]]] = [
    (0, 15, {}),
    (4, 63, {1: "Roller brush not installed",
             3: "Roller brush blocked — clean it"}),  # bits 4-9
    (6, 1, {}),
    (1, 1, {1: "Dirty water tank not installed"}),   # bit 11
    (1, 1, {1: "Dirty water tank full — empty it"}),  # bit 12
    (1, 7, {}), (3, 15, {}), (4, 1, {}), (1, 1, {}), (1, 1, {}), (1, 1, {}),
    (1, 1, {1: "Vacuum tube blocked"}),   # bit 24
    (1, 1, {}),
    (1, 1, {1: "Station tube blocked"}),   # bit 26
    (1, 1, {}),
    (1, 1, {1: "Dirty water tank blocked"}),  # bit 28
]


def decode_field_alerts(value: int, table: list[tuple[int, int, dict[int, str]]]) -> list[str]:
    """Decode a warning/error bitfield into active English labels."""
    alerts: list[str] = []
    v = value
    for pos, cal, labels in table:
        if pos:
            v >>= pos
        field = v & cal
        if field in labels:
            alerts.append(labels[field])
    return alerts


# The H15 Mix also reports this bit when a self-clean pauses with a full tank.
DIRTY_TANK_FULL = {
    "key": "dirty_tank_full", "name": "Dirty water tank full", "data_key": "4.2",
    "bit_mask": 4096, "device_class": "problem", "icon": "mdi:cup-water",
}

# Binary alert sensors derived from warning/error bitfields.
ALERT_BINARY_SENSORS: list[dict] = [
    DIRTY_TANK_FULL,
    {"key": "dirty_tank_not_clean", "name": "Dirty water tank needs cleaning", "data_key": "4.1",
     "bit_mask": 256, "device_class": "problem", "icon": "mdi:cup-water"},
    {"key": "dirty_tank_missing", "name": "Dirty water tank missing", "data_key": "4.2",
     "bit_mask": 2048, "device_class": "problem", "icon": "mdi:cup-off-outline"},
    {"key": "clean_water_empty", "name": "Clean water tank empty", "data_key": "4.1",
     "bit_mask": 1, "device_class": "problem", "icon": "mdi:water-alert"},
    {"key": "detergent_empty", "name": "Detergent empty", "data_key": "4.1",
     "bit_mask": 2, "device_class": "problem", "icon": "mdi:bottle-tonic-outline"},
    {"key": "needs_self_clean", "name": "Self-cleaning recommended (dirty brush/tube)", "data_key": "4.1",
     "bit_mask": 12, "device_class": "problem", "icon": "mdi:broom"},
]

# Binary properties: (siid, piid): meta.
#   bit_mask=N  -> on when (value & N) != 0 (instead of value != 0)
KNOWN_BINARY_PROPS: dict[tuple[int, int], dict] = {
    # 17.8 = automatic detergent state (1=enabled, 0=disabled).
    (17, 8): {"key": "auto_detergent_17", "name": "Auto detergent (sensor)", "icon": "mdi:bottle-tonic-plus", "diagnostic": True},
}

# H15 Pro FoamWash: automatic foam, "Cleaning Solution Injection" in the app,
# which reads it as `state === 0`. Toggled on a real device (issue #19).
H15_FOAMWASH_BINARY_PROPS: dict[tuple[int, int], dict] = {
    (1, 84): {"key": "cleaning_solution_injection", "name": "Cleaning solution injection",
              "icon": "mdi:chart-bubble", "diagnostic": True, "inverted": True},
}
# Read for the FoamWash in addition to the H15 Mix properties.
H15_FOAMWASH_EXTRA_KEYS = ((1, 84), (4, 1), (17, 9), (17, 10))

# ---------------------------------------------------------------------------
# Writable controls (set_properties)
# ---------------------------------------------------------------------------

# Boolean switches. optimistic=True means the device does not report the
# current value, so Home Assistant reflects the last command sent.
KNOWN_SWITCH_PROPS: dict[tuple[int, int], dict] = {
    (1, 3): {"key": "light_control", "name": "Light", "icon": "mdi:lightbulb", "optimistic": True},
    (1, 4): {"key": "auto_mix_detergent", "name": "Auto detergent mixing", "icon": "mdi:bottle-tonic-plus", "optimistic": True},
    # "inverted": 0 means enabled. The Dreamehome plugin for w2306e reads these
    # as `state == 0` and writes `v ? 0 : 1`; checked against the app on a real
    # H14 Pro (auto self-clean off = 1, auto drying on = 0).
    (1, 7): {"key": "auto_backwash", "name": "Auto rinse", "icon": "mdi:water-sync", "inverted": True},
    (1, 9): {"key": "auto_dry_switch", "name": "Auto drying", "icon": "mdi:hair-dryer", "optimistic": True, "inverted": True},
    # App label: "Performing self-cleaning before drying" (timed-drying option).
    (1, 11): {"key": "time_dry_after_clean", "name": "Self-clean before timed drying", "icon": "mdi:timer-cog", "optimistic": True, "inverted": True},
    (16, 3): {"key": "elec_water", "name": "Electrolysis (custom)", "icon": "mdi:flash", "inverted": True, "optimistic": True, "config": True},
    (16, 6): {"key": "custom_switch", "name": "Custom mode", "icon": "mdi:tune-variant"},
}

# Number controls: {min, max, step, unit} (+ optimistic when unreadable)
KNOWN_NUMBER_PROPS: dict[tuple[int, int], dict] = {
    # App slider has 3 stops: 0 (mute), 30 (low), 60 (high).
    (1, 14): {"key": "volume", "name": "Voice volume", "icon": "mdi:volume-high", "min": 0, "max": 60, "step": 30, "optimistic": True},
    # Custom-mode settings. These are configuration controls rather than
    # primary operational controls.
    (16, 1): {"key": "clean_power", "name": "Suction power (custom)", "icon": "mdi:fan", "min": 0, "max": 3, "step": 1, "config": True},
    (16, 2): {"key": "clean_water", "name": "Water flow (custom)", "icon": "mdi:water", "min": 0, "max": 3, "step": 1, "config": True},
}

# Time controls (seconds since midnight, 0..86399).
KNOWN_TIME_PROPS: dict[tuple[int, int], dict] = {
    (1, 12): {
        "key": "time_dry_time",
        "name": "Scheduled drying time",
        "icon": "mdi:clock-time-four-outline",
        "optimistic": True,
        "config": True,
    },
}

_H14_DRY_SCHEDULE_DAYS: tuple[str, ...] = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


def decode_h14_dry_schedule(raw: Any) -> tuple[bool, list[str]]:
    """Decode H14 PropTimeDryCircle (1.13) into (schedule_enabled, schedule_days).

    Decimal digits from the Dreamehome plugin:
    - 10^0..10^6: Monday..Sunday (1 = active)
    - 10^7: 1 when scheduled drying is enabled without weekday selection
    - 0: schedule disabled
    """
    if raw is None or isinstance(raw, bool):
        return False, []
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return False, []
    if value <= 0:
        return False, []
    days = [
        day
        for index, day in enumerate(_H14_DRY_SCHEDULE_DAYS)
        if (value // (10**index)) % 10 == 1
    ]
    enabled = ((value // 10_000_000) % 10 == 1) or bool(days)
    return enabled, days

# Select controls: {options: {int_value: option_key}}
# option_key is translated via entity.select.<key>.state.<option_key>.
KNOWN_SELECT_PROPS: dict[tuple[int, int], dict] = {
    (1, 8): {
        "key": "self_clean_mode",
        "name": "Self-cleaning mode",
        "icon": "mdi:water-sync",
        "options": {2: "quick", 3: "deep", 4: "smart"},
        "optimistic": True,
        "config": True,
    },
    (1, 10): {
        "key": "auto_dry_mode",
        "name": "Drying mode",
        "icon": "mdi:hair-dryer",
        "options": {3: "ultra_fast", 2: "quiet"},
        "read_aliases": {1: 3},
        "optimistic": True,
        "config": True,
    },
    (23, 1): {
        "key": "power_wheel",
        "name": "Traction force",
        "icon": "mdi:car-traction-control",
        # Verified on H14 Pro (app): 0 = balanced, 1 = light, 2 = strong.
        # Dict order = display order (light, balanced, strong).
        "options": {1: "light", 0: "balanced", 2: "strong"},
        "optimistic": True,
    },
}

# Buttons send a fixed value as a one-shot command
KNOWN_BUTTON_PROPS: dict[tuple[int, int], dict] = {
    (1, 1): {"key": "start_self_clean", "name": "Start self-cleaning", "icon": "mdi:water-sync", "press_value": 1},
    (1, 2): {"key": "start_self_dry", "name": "Start self-drying", "icon": "mdi:hair-dryer", "press_value": 1},
}

# H14 settings the cloud cache never holds (only the last command sent was
# known before). They are read directly from the device on every poll, as the
# app does when it opens its settings page (verified on an H14 Pro).
H14_LIVE_KEYS: tuple[tuple[int, int], ...] = tuple(sorted(
    set(KNOWN_SWITCH_PROPS)
    | set(KNOWN_NUMBER_PROPS)
    | set(KNOWN_SELECT_PROPS)
    | set(KNOWN_TIME_PROPS)
    | {(1, 13), (16, 3), (1, 53), (1, 55)}
))

# H14 warnings and faults, read with the settings. The vacuum does not always
# push the end of an alert, and the cloud cache then keeps it for days (seen on
# an H14 Pro). Not in H14_LIVE_KEYS: the cache may still update them, since the
# vacuum does not answer every read.
H14_ALERT_KEYS: tuple[tuple[int, int], ...] = ((4, 1), (4, 2))

# Properties driven only by real-time MQTT push. Slow cloud polling must not
# overwrite these rapidly changing values.
MQTT_ONLY_KEYS: set[tuple[int, int]] = {(1, 29), (1, 30)}

# Read once, from the cloud cache and from the vacuum, when the diagnostics are
# downloaded: the properties the Dreamehome app knows on at least one wet & dry
# model, plus a few status values. The settings come first, in case the time
# runs out. Never add 1.5, the serial number.
DIAGNOSTICS_SCAN_KEYS: tuple[tuple[int, int], ...] = (
    (2, 1), (16, 1), (16, 2), (16, 3), (16, 4), (16, 6), (16, 7), (16, 8),
    *((1, piid) for piid in (
        1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14, 17,
        67, 75, 76, 77, 81, 82, 83, 84, 85, 86, 87,
    )),
    (23, 1), (24, 1), (24, 2), (25, 1), (26, 1), (26, 2), (26, 3),
    *((27, piid) for piid in range(1, 8)), (28, 1), (10, 1), (13, 2),
    (3, 1), (4, 1), (4, 2), (4, 3), (4, 6), (4, 7),
    (6, 6), (6, 7), (7, 6), (7, 7), (17, 8), (17, 9), (17, 10), (19, 2), (19, 3),
    (20, 2), (20, 3), (21, 6), (21, 7), (22, 2), (22, 3), (22, 6), (22, 7),
    *((1, piid) for piid in (28, 29, 30, 47, 53, 54, 55, 56, 57, 64)),
    (200, 1), (200, 3), *((88, piid) for piid in range(1, 6)),
)

# Start time and duration of the last clean. Asked outside a cleaning, a vacuum
# seems to answer its own clock and 0, and the cloud cache then keeps that answer
# (issue #19). Only read them from the cache; the vacuum pushes them after a clean.
LAST_CLEAN_KEYS: frozenset[tuple[int, int]] = frozenset({(1, 47), (1, 64)})
CLEAN_COUNT_KEY = (1, 54)

CONF_REGION = "region"
CONF_COUNTRY = "country"
# Country every login used before country support (kept for existing entries)
LEGACY_COUNTRY = "DE"
CONF_DEVICE_ID = "device_id"
CONF_PROFILE = "profile"
PROFILE_SCHEMA_KEY = "_profile_schema"

# The servers offered in the forms: only those that exist (see REGION_URLS).
REGIONS = {
    "auto": "Automatic",
    "eu": "Europe",
    "cn": "China",
    "us": "United States",
    "ru": "Russia",
    "sg": "Singapore / Southeast Asia / Australia",
    "kr": "South Korea",
}


# Every wet & dry stick vacuum has a model ID starting with this. A Dreame
# account can also hold robot vacuums and other devices.
WET_DRY_MODEL_PREFIX = "dreame.hold."

# Model-specific definitions; legacy H14 tables above are unchanged.
H14_PRO_MODEL = "dreame.hold.w2306e"
# Same settings and polarities, checked against the app by Vinsdef87; also
# reported by Loul43210 (rickylabs/dreame-wet-dry-vacuum-home-assistant#2).
H14_PRO_MODEL_ALT = "dreame.hold.w2306f"
H14_PRO_MODELS = frozenset({H14_PRO_MODEL, H14_PRO_MODEL_ALT})
# H14 Dual: same property layout as the H14 Pro (checked against live exports
# on w2318b and w2318e) plus a second roller brush reported as 7.7.
H14_DUAL_MODEL = "dreame.hold.w2318b"
H14_DUAL_MODEL_ALT = "dreame.hold.w2318e"
H14_DUAL_MODELS = frozenset({H14_DUAL_MODEL, H14_DUAL_MODEL_ALT})
H15_PRO_HEAT_MODEL = "dreame.hold.w2449e"
# Some H15 Pro Heat units report w2449g, with the same state table as w2449e
# (found by rickylabs: https://github.com/rickylabs/dreame-wet-dry-vacuum-home-assistant).
H15_PRO_HEAT_MODEL_ALT = "dreame.hold.w2449g"
# w2449n (issue #18): its status codes all exist in the same state table.
H15_PRO_HEAT_MODEL_N = "dreame.hold.w2449n"
H15_PRO_HEAT_MODELS = frozenset(
    {H15_PRO_HEAT_MODEL, H15_PRO_HEAT_MODEL_ALT, H15_PRO_HEAT_MODEL_N}
)

# H15 Pro: the Pro Heat telemetry, without hot water, light or smart drying.
H15_PRO_MODELS = frozenset({"dreame.hold.w2448e"})
# No sensor for these: a single roller brush (7.7), and a dirty water tank status
# (4.6) that can stay on "full" after the tank was emptied. The alert uses 4.2.
H15_PRO_SKIPPED_SENSORS = frozenset({(4, 6), (7, 7)})

H15_MIX_MODELS = frozenset({"dreame.hold.w2506", "dreame.hold.w2506f"})
# Observed on w2506. Only expose the shared properties that apply to the Mix.
H15_MIX_SENSOR_KEYS = (
    (2, 1), (3, 1), (1, 28), (1, 29), (1, 30), (1, 47), (1, 54), (1, 64),
    (6, 7), (19, 3),
)
# H15 Mix keyDefine v6. The activity comes from 2.1, not Pro Heat's 1.28.
H15_MIX_STATUS = {
    **dict.fromkeys((1, 16, 17, 18, 19, 20, 21, 22, 40, 41), "mopping"),
    **dict.fromkeys((6, 23, 24, 25, 32, 33), "drying"),
    **dict.fromkeys((26, 27, 28), "hot_water_self_cleaning"),
    **dict.fromkeys((11, 30, 31), "self_cleaning_paused"),
    2: "offline", 3: "standby", 4: "charging", 5: "self_cleaning",
    7: "sleeping", 8: "vacuuming", 9: "add_clean_water",
    10: "mopping_paused", 12: "drying_paused", 13: "updating",
    14: "updating_voice_package", 15: "charged", 29: "vacuuming_paused",
    46: "carpet_spot_cleaning", 48: "carpet_spot_cleaning_paused",
}

# H15 Pro FoamWash: same telemetry layout as the H15 Mix (diagnostics of a
# w2515e). Status table from the model's keyDefine v6; 28 and 34 were also
# observed on the device. 37 is a paused smart self-cleaning in the app's code.
# The app's alert table for this model has the same bits as ALERT_BINARY_SENSORS.
H15_FOAMWASH_MODELS = frozenset({"dreame.hold.w2515e"})
H15_FOAMWASH_STATUS = {
    **dict.fromkeys((1, 16, 17, 18, 19, 20, 21, 22, 40, 41), "mopping"),
    **dict.fromkeys((6, 23, 24, 25, 32, 33, 34, 35), "drying"),
    **dict.fromkeys((26, 27, 28, 36), "hot_water_self_cleaning"),
    **dict.fromkeys((11, 30, 31, 37, 44), "self_cleaning_paused"),
    2: "offline", 3: "standby", 4: "charging", 5: "self_cleaning",
    7: "sleeping", 8: "vacuuming", 9: "add_clean_water",
    10: "mopping_paused", 12: "drying_paused", 13: "updating",
    14: "updating_voice_package", 15: "charged", 29: "vacuuming_paused",
}

# T16 Pro Heat: verified against the Dreamehome app on EU hardware (w2625l).
T16_PRO_HEAT_MODEL = "dreame.hold.w2625l"
T16_PRO_STEAM_MODEL = "dreame.hold.w2619e"

# Values decoded from the Dreamehome common plugin/resource package delivered
# for dreame.hold.w2449e, plus UI states verified against the user's H15.
H15_WORK_MODE_MAP = {
    1: "Power on",
    2: "Power off",
    3: "Standby",
    4: "Charging",
    5: "Self-cleaning",
    6: "Self-drying",
    7: "Sleeping",
    8: "Convenient",
    9: "Adding clean water",
    10: "Washing paused",
    11: "Cleaning paused",
    12: "Drying paused",
    13: "OTA upgrading",
    14: "Voice upgrading",
    15: "Charging complete",
    16: "Auto cleaning",
    17: "Degerming",
    18: "Water suction",
    19: "Quiet cleaning",
    20: "Quick cleaning",
    21: "Strong cleaning",
    22: "Personalized cleaning",
    23: "Fast drying",
    24: "Faster drying",
    25: "Quiet drying",
    26: "Fast self-cleaning",
    27: "Deep self-cleaning",
    28: "Smart self-cleaning",
    29: "Convenient paused",
    30: "Fast self-cleaning paused",
    31: "Deep self-cleaning paused",
    32: "Fast self-cleaning drying",
    33: "Deep self-cleaning drying",
    34: "Smart self-cleaning drying",
    35: "Retry drying",
    36: "Retry self-cleaning",
    37: "Smart self-cleaning paused",
    40: "Power mode",
    41: "Hot water cleaning",
    42: "Hot water self-cleaning",
    43: "Hot water self-cleaning paused",
}

H15_SUCTION_MAP = {
    1: "Gentle",
    2: "Standard",
    3: "Strong",
}

H15_WATER_LEVEL_MAP = {
    1: "Low / legacy",
    2: "Standard",
    3: "High",
}

H15_CLEANING_MODE_MAP = {
    1: "Quiet Mode",
    3: "Turbo Mode",
    4: "Personalized Mode",
}

# Live-verified on dreame.hold.w2625l (T16 Pro Heat):
# 1 = Eco Mode (Öko-Modus), 8 = Wood Floor Care Mode (Holzpflege-Modus),
# 4 = Personalized Mode (Personalisierter Modus).
T16_CLEANING_MODE_MAP: dict[int, str] = {
    1: "Eco Mode",
    8: "Wood Floor Care Mode",
    4: "Personalized Mode",
}

H15_HOT_WATER_MAP = {
    0: "Off",
    1: "Mild",
    2: "Standard",
    3: "Thermal",
}

H15_TRACTION_MAP = {
    0: "Balanced",
    1: "Gentle",
    2: "Turbo",
}

H15_MOISTURE_SENSITIVITY_MAP = {
    2: "Low Sensitivity",
    3: "Medium Sensitivity",
    4: "High Sensitivity",
}

H15_SELF_CLEAN_MODE_MAP = {
    2: "Standard Immersive Self-Cleaning",
    3: "Deep-Clean Immersive Self-Cleaning",
    4: "Smart Self-Cleaning",
    5: "Hot-Water Self-Cleaning",
}

H15_DRY_MODE_MAP = {
    1: "High-Speed",
    3: "Super-Speed",
}

H15_DETERGENT_MODE_MAP = {
    2: "Smart Mode",
    3: "Powerful stain removal",
}

# Live-verified on dreame.hold.w2625l (T16 Pro Heat):
# 2 = Intelligent, 4 = High, 5 = Normal, 6 = Gentle (Sanfte Konzentration).
T16_DETERGENT_MODE_MAP: dict[int, str] = {
    2: "Intelligent",
    4: "High",
    5: "Normal",
    6: "Gentle",
}

# Known app-facing properties worth probing explicitly even when the broad
# iotstatus cache omits them. This is read-only.
H15_TARGETED_KEYS: tuple[tuple[int, int], ...] = (
    # SIID 1: all properties defined by Dreame's Vacuum model plus the
    # additional w2449e values already observed from cloud/MQTT.
    (1, 1), (1, 2), (1, 3), (1, 4), (1, 6), (1, 7), (1, 8), (1, 9),
    (1, 10), (1, 11), (1, 12), (1, 13), (1, 14), (1, 17),
    (1, 28), (1, 29), (1, 30),
    (1, 33), (1, 34), (1, 35), (1, 36), (1, 47),
    (1, 49), (1, 50), (1, 51), (1, 52),
    (1, 53), (1, 54), (1, 55), (1, 56), (1, 57),
    (1, 64), (1, 65), (1, 66), (1, 67), (1, 68), (1, 69),
    (1, 70), (1, 71), (1, 72), (1, 73),
    (1, 75), (1, 76), (1, 77), (1, 81), (1, 82), (1, 83),

    # Standard/status and warning services.
    (2, 1), (3, 1),
    (4, 1), (4, 2), (4, 3), (4, 5), (4, 6), (4, 7), (4, 38),

    # Consumables / model services defined by the downloaded Dreame plugin.
    (6, 6), (6, 7), (7, 6), (7, 7), (10, 1), (13, 2),
    (16, 1), (16, 2), (16, 3), (16, 4), (16, 6), (16, 7), (16, 8),
    (19, 2), (19, 3),
    (20, 2), (20, 3), (21, 6), (21, 7), (22, 6), (22, 7),
    (23, 1), (24, 1), (25, 1),
    (26, 1), (26, 2), (26, 3), (26, 4), (26, 5),

    # The common plugin also defines a DeviceControl service. The H15 resource
    # disables normal remote control, so these are diagnostic read probes only.
    (100, 1), (100, 2), (100, 3), (100, 4), (100, 5), (100, 6),
)

H15_PROPERTY_META: dict[tuple[int, int], dict[str, Any]] = {
    (1, 1): {
        "name": "Self-cleaning command raw",
        "confidence": "plugin",
        "icon": "mdi:waves-arrow-up",
        "diagnostic": True,
        "note": "Dreame plugin property PropSelfCleaning. Exposed read-only on H15; no write is performed.",
    },
    (1, 2): {
        "name": "Self-drying command raw",
        "confidence": "plugin",
        "icon": "mdi:hair-dryer",
        "diagnostic": True,
        "note": "Dreame plugin property PropSelfDrying. Exposed read-only on H15; no write is performed.",
    },
    (1, 3): {
        "name": "Roller brush head light raw",
        "confidence": "plugin",
        "icon": "mdi:lightbulb-outline",
        "diagnostic": True,
        "note": "Dreame PropLightControl. w2449e resource has brushLight=false, so this is expected to be unsupported/hidden.",
    },
    (1, 4): {
        "name": "Auto detergent mixing raw",
        "confidence": "plugin",
        "icon": "mdi:bottle-tonic-plus-outline",
        "diagnostic": True,
        "note": "Dreame plugin property PropAutoMixDetergent. Read-only until H15 write semantics are verified.",
    },
    (1, 6): {
        "name": "High-level mode raw",
        "confidence": "plugin",
        "icon": "mdi:tune-variant",
        "diagnostic": True,
        "note": "Dreame plugin property PropHighLevelMode.",
    },
    (1, 7): {
        "name": "Return to automatic wash & dry",
        "confidence": "confirmed",
        "icon": "mdi:home-import-outline",
        "diagnostic": False,
        "value_map": {0: "On", 1: "Off"},
        "note": "Dreame plugin property PropAutoBackwash. H15 UI verified raw 1 while Return to Automatic Wash & Dry is off.",
    },
    (1, 8): {
        "name": "Self-cleaning mode",
        "confidence": "plugin",
        "icon": "mdi:waves-arrow-up",
        "diagnostic": False,
        "value_map": H15_SELF_CLEAN_MODE_MAP,
        "note": "Dreame PropSelfCleanWaterMode. Plugin maps 2=Standard Immersive, 3=Deep-Clean Immersive, 4=Smart; 5 is the hot-water self-clean mode.",
    },
    (1, 9): {
        "name": "Auto roller brush drying",
        "confidence": "plugin",
        "icon": "mdi:hair-dryer",
        "diagnostic": False,
        "value_map": {0: "On", 1: "Off"},
        "note": "Dreame PropAutoDrySwitch. App code explicitly treats raw 0 as enabled and writes 0 for On / 1 for Off.",
    },
    (1, 10): {
        "name": "Drying mode",
        "confidence": "confirmed",
        "icon": "mdi:weather-sunny",
        "diagnostic": False,
        "value_map": H15_DRY_MODE_MAP,
        "note": "Dreame PropAutoDryMode. w2449e UI/code maps 1=High-Speed and 3=Super-Speed.",
    },
    (1, 11): {
        "name": "Timed drying after cleaning",
        "confidence": "plugin",
        "icon": "mdi:timer-cog-outline",
        "diagnostic": True,
        "note": "Dreame plugin property PropTimeDryAfterCleanSwitch.",
    },
    (1, 12): {
        "name": "Scheduled drying time raw",
        "confidence": "plugin",
        "icon": "mdi:clock-outline",
        "diagnostic": True,
        "note": "Dreame plugin property PropTimeDryValue.",
    },
    (1, 13): {
        "name": "Scheduled drying repeat raw",
        "confidence": "plugin",
        "icon": "mdi:calendar-sync",
        "diagnostic": True,
        "note": "Dreame plugin property PropTimeDryCircle.",
    },
    (1, 14): {
        "name": "Voice volume",
        "confidence": "plugin",
        "icon": "mdi:volume-high",
        "unit": "%",
        "diagnostic": False,
        "note": "Dreame plugin property PropVolume.",
    },
    (1, 17): {
        "name": "Voice language pack",
        "confidence": "plugin",
        "icon": "mdi:translate",
        "diagnostic": False,
        "note": "Dreame plugin property PropVoicePacketId. The app currently shows English in use.",
    },
    (1, 28): {
        "name": "Work mode",
        "confidence": "confirmed",
        "icon": "mdi:state-machine",
        "diagnostic": False,
        "value_map": H15_WORK_MODE_MAP,
        "note": "Dreame plugin property PropWorkMode. Raw 7 was verified against the app as Sleeping.",
    },
    (1, 29): {
        "name": "Washing level",
        "confidence": "plugin",
        "icon": "mdi:waves",
        "diagnostic": True,
        "note": "Dreame plugin property PropLevelWashing.",
    },
    (1, 30): {
        "name": "Drying level",
        "confidence": "plugin",
        "icon": "mdi:weather-windy",
        "diagnostic": True,
        "note": "Dreame plugin property PropLevelDrying.",
    },
    (1, 47): {
        "name": "Last-clean timestamp candidate",
        "confidence": "candidate",
        "icon": "mdi:clock-outline",
        "diagnostic": True,
        "note": "Raw value has Unix-timestamp shape; keep raw until a controlled cleaning session confirms it.",
    },
    (1, 53): {
        "name": "Total working time",
        "confidence": "plugin",
        "icon": "mdi:timer-outline",
        "diagnostic": True,
        "note": "Dreame plugin property PropTotalTime.",
    },
    (1, 54): {
        "name": "Clean count",
        "confidence": "plugin",
        "icon": "mdi:counter",
        "diagnostic": False,
        "note": "Dreame plugin property PropTotalTimes.",
    },
    (1, 55): {
        "name": "Start time raw",
        "confidence": "plugin",
        "icon": "mdi:clock-start",
        "diagnostic": True,
        "note": "Dreame plugin property PropStartTime.",
    },
    (1, 56): {
        "name": "Total self-dry time raw",
        "confidence": "plugin",
        "icon": "mdi:timer-outline",
        "diagnostic": True,
        "note": "Dreame plugin property PropTotalTimeSelfDry; unit still needs H15 confirmation.",
    },
    (1, 57): {
        "name": "Total self-clean time raw",
        "confidence": "plugin",
        "icon": "mdi:timer-outline",
        "diagnostic": True,
        "note": "Dreame plugin property PropTotalTimeSelfClean; unit still needs H15 confirmation.",
    },
    (1, 64): {
        "name": "Last clean mild-dirt time raw",
        "confidence": "candidate",
        "icon": "mdi:chart-timeline-variant",
        "diagnostic": True,
        "note": "The Dreame CleanLog code reads PIID 64-66 in order for mild/moderate/severe dirt duration. Unit still needs confirmation.",
    },
    (1, 65): {
        "name": "Last clean moderate-dirt time raw",
        "confidence": "candidate",
        "icon": "mdi:chart-timeline-variant",
        "diagnostic": True,
        "note": "The Dreame CleanLog code reads PIID 64-66 in order for mild/moderate/severe dirt duration. Unit still needs confirmation.",
    },
    (1, 66): {
        "name": "Last clean severe-dirt time raw",
        "confidence": "candidate",
        "icon": "mdi:chart-timeline-variant",
        "diagnostic": True,
        "note": "The Dreame CleanLog code reads PIID 64-66 in order for mild/moderate/severe dirt duration. Unit still needs confirmation.",
    },
    (1, 67): {
        "name": "Cleaning solution ratio mode",
        "confidence": "plugin",
        "icon": "mdi:bottle-tonic-plus-outline",
        "diagnostic": False,
        "value_map": H15_DETERGENT_MODE_MAP,
        "note": "Dreame PropDetergentFav. w2449e has allowSterilize=false, so raw 2=Smart Mode and raw 3=Powerful stain removal.",
    },
    (1, 75): {
        "name": "Scheduled wash & dry mode",
        "confidence": "plugin",
        "icon": "mdi:washing-machine",
        "diagnostic": False,
        "note": "Dreame plugin property PropAutoCleanMode.",
    },
    (1, 76): {
        "name": "Scheduled wash & dry start time raw",
        "confidence": "plugin",
        "icon": "mdi:clock-start",
        "diagnostic": True,
        "note": "Dreame plugin property PropTimeCleanValue.",
    },
    (1, 77): {
        "name": "Scheduled wash & dry repeat raw",
        "confidence": "plugin",
        "icon": "mdi:calendar-sync",
        "diagnostic": True,
        "note": "Dreame plugin property PropTimeCleanCircle.",
    },
    (1, 81): {
        "name": "Return self-cleaning wash mode",
        "confidence": "plugin",
        "icon": "mdi:waves-arrow-up",
        "diagnostic": True,
        "note": "Dreame plugin property PropBackSelfCleanWaterMode.",
    },
    (1, 82): {
        "name": "Return self-cleaning dry mode",
        "confidence": "plugin",
        "icon": "mdi:weather-sunny",
        "diagnostic": True,
        "note": "Dreame plugin property PropBackSelfCleanDryMode.",
    },
    (1, 83): {
        "name": "Scheduled self-dry mode",
        "confidence": "plugin",
        "icon": "mdi:calendar-clock",
        "diagnostic": True,
        "note": "Dreame plugin property PropTimeSelfDryMode.",
    },
    (2, 1): {
        "name": "Cloud status code raw",
        "confidence": "candidate",
        "icon": "mdi:state-machine",
        "diagnostic": True,
        "note": "Observed mirroring latestStatus and often 1.28. Kept raw until independent semantics are proven.",
    },
    (3, 1): {
        "name": "Battery",
        "confidence": "confirmed",
        "icon": "mdi:battery",
        "unit": "%",
        "device_class": "battery",
        "state_class": "measurement",
        "diagnostic": False,
        "note": "Confirmed H15 battery percentage.",
    },
    (4, 1): {
        "name": "Warnings raw",
        "confidence": "plugin",
        "icon": "mdi:alert-outline",
        "diagnostic": True,
        "bitfield": True,
        "note": "Dreame plugin property PropWarn. H15 bit meanings remain under test.",
    },
    (4, 2): {
        "name": "Errors raw",
        "confidence": "plugin",
        "icon": "mdi:alert-circle-outline",
        "diagnostic": True,
        "bitfield": True,
        "note": "Dreame plugin property PropError. H15 bit meanings remain under test.",
    },
    (4, 3): {
        "name": "Warning push raw",
        "confidence": "plugin",
        "icon": "mdi:bell-alert-outline",
        "diagnostic": True,
        "bitfield": True,
        "note": "Dreame plugin property PropWarnPush.",
    },
    (4, 5): {
        "name": "Raw 4.5",
        "confidence": "unmapped",
        "icon": "mdi:code-array",
        "diagnostic": True,
        "note": "Observed list value on H15; do not inherit H14 water semantics until verified.",
    },
    (4, 6): {
        "name": "Dirty water tank status",
        "confidence": "confirmed",
        "icon": "mdi:water-alert-outline",
        "diagnostic": True,
        "value_map": {0: "Normal", 81: "Full"},
        "note": "H15-only live comparison: raw 81 coincided with the app's Used water tank is full alert and error bit 4096; a later export after the alert cleared returned raw 0. Other raw values are unknown; this is a state, not a percentage.",
    },
    (4, 7): {
        "name": "Raw 4.7",
        "confidence": "unmapped",
        "icon": "mdi:code-array",
        "diagnostic": True,
        "note": "Observed list value on H15; do not inherit H14 suction semantics until verified.",
    },
    (4, 38): {
        "name": "Raw 4.38",
        "confidence": "unmapped",
        "icon": "mdi:code-tags",
        "diagnostic": True,
    },
    (6, 6): {
        "name": "Roller brush maximum life raw",
        "confidence": "plugin",
        "icon": "mdi:rotate-right",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame FrontBrush/PropFrontBrushMaxHeal.",
    },
    (6, 7): {
        "name": "Roller brush — minutes left",
        "confidence": "confirmed",
        "icon": "mdi:rotate-right",
        "unit": "min",
        "device_class": "duration",
        "state_class": "measurement",
        "diagnostic": False,
        "remaining_time": True,
        "note": "Dreame FrontBrush/PropFrontBrushLeftHeal. App percentage/hours matched the raw minutes.",
    },
    (7, 6): {
        "name": "Rear brush maximum life raw",
        "confidence": "plugin",
        "icon": "mdi:rotate-right",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame BackBrush/PropBackBrushMaxHeal. Optional service on H15.",
    },
    (7, 7): {
        "name": "Rear brush remaining raw",
        "confidence": "plugin",
        "icon": "mdi:rotate-right",
        "unit": "min",
        "device_class": "duration",
        "diagnostic": True,
        "remaining_time": True,
        "note": "Dreame BackBrush service. H15 currently reports -1, so this accessory is likely unsupported.",
    },
    (10, 1): {
        "name": "Dip angle level",
        "confidence": "plugin",
        "icon": "mdi:angle-acute",
        "diagnostic": True,
        "note": "Dreame plugin property PropDipAngleLevel.",
    },
    (16, 1): {
        "name": "Suction setting",
        "confidence": "confirmed",
        "icon": "mdi:fan",
        "diagnostic": False,
        "value_map": H15_SUCTION_MAP,
        "note": "Dreame PropCleanPower. H15 UI: Gentle/Standard/Strong.",
    },
    (16, 2): {
        "name": "Water level",
        "confidence": "confirmed",
        "icon": "mdi:water",
        "diagnostic": False,
        "value_map": H15_WATER_LEVEL_MAP,
        "note": "Dreame PropCleanWater. H15 UI exposes Standard and High; value 1 is retained as legacy/low until observed.",
    },
    (16, 6): {
        "name": "Personalized mode flag",
        "confidence": "plugin",
        "icon": "mdi:tune-variant",
        "diagnostic": True,
        "note": "Dreame PropCustomSwitch.",
    },
    (16, 7): {
        "name": "Cleaning mode",
        "confidence": "confirmed",
        "icon": "mdi:broom",
        "diagnostic": False,
        "value_map": H15_CLEANING_MODE_MAP,
        "note": "Dreame internal PropVoiceName; w2449e resource enables correctPropVoiceName. H15 UI maps 1=Quiet, 3=Turbo, 4=Personalized.",
    },
    (16, 8): {
        "name": "Hot water mode",
        "confidence": "confirmed",
        "icon": "mdi:water-thermometer",
        "diagnostic": False,
        "value_map": H15_HOT_WATER_MAP,
        "note": "Dreame PropCustomHotWaterMode. H15 UI: Off/Mild/Standard/Thermal.",
    },
    (13, 2): {
        "name": "Electrolyzed water setting raw",
        "confidence": "plugin",
        "icon": "mdi:flash-outline",
        "diagnostic": True,
        "note": "Dreame ElectrolyzedWater/PropElectrolyzedWaterSwitch. w2449e resource disables this setting in the UI.",
    },
    (16, 3): {
        "name": "Electrolyzed water raw",
        "confidence": "plugin",
        "icon": "mdi:flash-outline",
        "diagnostic": True,
        "note": "Dreame VacuumExtend/PropElecWater. w2449e does not expose the electrolyzed-water setting in its UI.",
    },
    (16, 4): {
        "name": "Brush speed raw",
        "confidence": "plugin",
        "icon": "mdi:rotate-right",
        "diagnostic": True,
        "note": "Dreame VacuumExtend/PropBrushSpeed. Not shown in the current H15 UI.",
    },
    (19, 2): {
        "name": "Filter maximum life raw",
        "confidence": "plugin",
        "icon": "mdi:air-filter",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame Filter/PropFilterMaxHeal.",
    },
    (19, 3): {
        "name": "Filter — minutes left",
        "confidence": "confirmed",
        "icon": "mdi:air-filter",
        "unit": "min",
        "device_class": "duration",
        "state_class": "measurement",
        "diagnostic": False,
        "remaining_time": True,
        "note": "Dreame Filter/PropFilterLeftHeal. App percentage/hours matched the raw minutes.",
    },
    (20, 2): {
        "name": "Dust bag maximum life raw",
        "confidence": "plugin",
        "icon": "mdi:sack-outline",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame DustBag/PropDustBagMaxHeal. Optional service; not currently observed on this H15.",
    },
    (20, 3): {
        "name": "Dust bag remaining raw",
        "confidence": "plugin",
        "icon": "mdi:sack-outline",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame DustBag/PropDustBagLeftHeal. Optional service; not currently observed on this H15.",
    },
    (21, 6): {
        "name": "Suction brush maximum life raw",
        "confidence": "plugin",
        "icon": "mdi:rotate-right",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame SuckBrush/PropSuckBrushMaxHeal. Optional service.",
    },
    (21, 7): {
        "name": "Suction brush remaining raw",
        "confidence": "plugin",
        "icon": "mdi:rotate-right",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame SuckBrush/PropSuckBrushLeftHeal. Optional service.",
    },
    (22, 6): {
        "name": "Suction filter maximum life raw",
        "confidence": "plugin",
        "icon": "mdi:air-filter",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame SuckFilter/PropSuckFilterMaxHeal. Optional service.",
    },
    (22, 7): {
        "name": "Suction filter remaining raw",
        "confidence": "plugin",
        "icon": "mdi:air-filter",
        "unit": "min",
        "diagnostic": True,
        "note": "Dreame SuckFilter/PropSuckFilterLeftHeal. Optional service.",
    },
    (23, 1): {
        "name": "GlideWheel traction",
        "confidence": "plugin",
        "icon": "mdi:car-traction-control",
        "diagnostic": False,
        "value_map": H15_TRACTION_MAP,
        "note": "Dreame Wheel/PropPowerWheel. App code maps raw 1=Gentle, 0=Balanced, 2=Turbo.",
    },
    (24, 1): {
        "name": "Lifting robotic arm modes raw",
        "confidence": "plugin",
        "icon": "mdi:robot-industrial-outline",
        "diagnostic": False,
        "decoder": "mechanical_arm_2449",
        "note": "Dreame MechanicalArm/PropMechanicalArmSwitch. w2449e uses inverted bits: bit0 Smart, bit3 Hot Water, bit2 Suction, bit4 Custom; 0 means selected. Bit1 is unused by the w2449e UI.",
    },
    (25, 1): {
        "name": "Global hot water mode raw",
        "confidence": "candidate",
        "icon": "mdi:water-thermometer-outline",
        "diagnostic": True,
        "note": "Dreame HotWater/PropGlobalHotWaterMode. Not yet observed in the H15 cache.",
    },
    (26, 1): {
        "name": "Smart drying",
        "confidence": "plugin",
        "icon": "mdi:weather-sunny-alert",
        "diagnostic": False,
        "value_map": {0: "On", 1: "Off"},
        "note": "Dreame Smart/PropSmartDrySwitch at 26.1. App code treats raw 0 as Smart Drying enabled.",
    },
    (26, 2): {
        "name": "Smart moisture protection",
        "confidence": "plugin",
        "icon": "mdi:water-sync",
        "diagnostic": False,
        "value_map": {0: "On", 1: "Off"},
        "note": "Dreame Smart/PropSmartReDrySwitch at 26.2. App code treats raw 0 as Smart Moisture Protection enabled.",
    },
    (26, 3): {
        "name": "Roller brush moisture sensitivity",
        "confidence": "plugin",
        "icon": "mdi:water-percent",
        "diagnostic": False,
        "value_map": H15_MOISTURE_SENSITIVITY_MAP,
        "note": "Dreame Smart/PropSmartDryRate at 26.3. App slider writes raw 2=Low, 3=Medium, 4=High.",
    },
    (26, 4): {
        "name": "Raw 26.4",
        "confidence": "unmapped",
        "icon": "mdi:code-tags",
        "diagnostic": True,
    },
    (26, 5): {
        "name": "Raw 26.5",
        "confidence": "unmapped",
        "icon": "mdi:code-tags",
        "diagnostic": True,
    },
    (100, 1): {
        "name": "Remote forward raw",
        "confidence": "plugin",
        "icon": "mdi:arrow-up",
        "diagnostic": True,
        "note": "Dreame DeviceControl/PropDeviceControlFront. w2449e has isSupportControl=false; diagnostic read only.",
    },
    (100, 2): {
        "name": "Remote backward raw",
        "confidence": "plugin",
        "icon": "mdi:arrow-down",
        "diagnostic": True,
        "note": "Dreame DeviceControl/PropDeviceControlBack. w2449e has isSupportControl=false; diagnostic read only.",
    },
    (100, 3): {
        "name": "Remote left raw",
        "confidence": "plugin",
        "icon": "mdi:arrow-left",
        "diagnostic": True,
        "note": "Dreame DeviceControl/PropDeviceControlLeft. w2449e has isSupportControl=false; diagnostic read only.",
    },
    (100, 4): {
        "name": "Remote right raw",
        "confidence": "plugin",
        "icon": "mdi:arrow-right",
        "diagnostic": True,
        "note": "Dreame DeviceControl/PropDeviceControlRight. w2449e has isSupportControl=false; diagnostic read only.",
    },
    (100, 5): {
        "name": "Remote left-back raw",
        "confidence": "plugin",
        "icon": "mdi:arrow-bottom-left",
        "diagnostic": True,
        "note": "Dreame DeviceControl/PropDeviceControlLeftBack. w2449e has isSupportControl=false; diagnostic read only.",
    },
    (100, 6): {
        "name": "Remote right-back raw",
        "confidence": "plugin",
        "icon": "mdi:arrow-bottom-right",
        "diagnostic": True,
        "note": "Dreame DeviceControl/PropDeviceControlRightBack. w2449e has isSupportControl=false; diagnostic read only.",
    },
}


def is_h15_pro_heat(model: str | None) -> bool:
    """Return whether a device uses the H15 Pro Heat profile."""
    return str(model or "").lower() in H15_PRO_HEAT_MODELS


H15_SELECT_SETTINGS: dict[tuple[int, int], dict[int, str]] = {
    (16, 7): H15_CLEANING_MODE_MAP,
    (16, 1): H15_SUCTION_MAP,
    (16, 2): {2: "Standard", 3: "High"},
    (16, 8): H15_HOT_WATER_MAP,
    (1, 8): {4: "Auto-Adjust", 2: "Standard", 3: "Deep-Clean"},
    (1, 10): H15_DRY_MODE_MAP,
    (23, 1): {1: H15_TRACTION_MAP[1], 0: H15_TRACTION_MAP[0], 2: H15_TRACTION_MAP[2]},
    (26, 3): H15_MOISTURE_SENSITIVITY_MAP,
    (1, 67): H15_DETERGENT_MODE_MAP,
    (25, 1): {1: "Mild", 2: "Standard", 3: "Thermal"},
    (1, 77): {0: "None", 10000000: "Once", 1111111: "Whole Week", 11111: "Weekday", 1100000: "Weekends"},
}

# (on, off) values differ from the legacy H14 switch implementation.
H15_SWITCH_SETTINGS: dict[tuple[int, int], tuple[int, int]] = {
    (1, 7): (0, 1),
    (1, 9): (0, 1),
    (26, 1): (0, 1),
    (26, 2): (0, 1),
    (16, 6): (1, 0),
    (1, 11): (0, 1),
}
# T16 Pro Heat (w2625l) switches verified against the Dreamehome app and live
# device dump: return auto-wash (1.7), auto brush drying (1.9), inverted auto
# detergent mixing (1.4: 0=on, 1=off), and custom cleaning mode (16.6).
# Does not expose H15-only switches (26.1, 26.2, 1.11) or brush light (1.3).
T16_SWITCH_SETTINGS: dict[tuple[int, int], tuple[int, int]] = {
    (1, 7): (0, 1),
    (1, 9): (0, 1),
    (1, 4): (0, 1),
    (16, 6): (1, 0),
}

H15_ARM_MODES: dict[int, str] = {0: "Smart", 3: "Hot Water", 2: "Suction", 4: "Custom"}
H15_NUMBER_SETTINGS: dict[tuple[int, int], tuple[int, int, int]] = {(1, 14): (0, 60, 30), (1, 76): (0, 86340, 60)}
H15_CONTROL_KEYS = (
    set(H15_SELECT_SETTINGS) | set(H15_SWITCH_SETTINGS) | set(H15_NUMBER_SETTINGS) | {(24, 1)}
)


def h15_setting_name(key: tuple[int, int]) -> str:
    """Return the profile name without duplicating H15/H14 mappings."""
    if key == (1, 4):
        return "Auto detergent mixing"
    if key == (1, 77):
        return "Wash and dry schedule"
    if key == (1, 76):
        return "Scheduled time (minutes after midnight)"
    if key == (25, 1):
        return "Default hot water temperature"
    if key == (16, 6):
        return "Custom cleaning enabled"
    return H15_PROPERTY_META[key]["name"]


def _current(props: dict[tuple[int, int], Any], key: tuple[int, int]) -> int:
    try:
        value = props[key]
        number = int(value)
        if isinstance(value, bool) or number != float(value) or number < 0:
            raise ValueError
        return number
    except (KeyError, TypeError, ValueError, OverflowError) as err:
        raise ValueError(f"Current H15 property {key[0]}.{key[1]} is unknown; refresh the device first") from err


def _reported(props: dict[tuple[int, int], Any], key: tuple[int, int]) -> int | None:
    """Return the value the device reported, or None when it never did."""
    return None if props.get(key) in (None, -1, "-1") else _current(props, key)


def h15_hot_water_or_off(raw: Any) -> Any:
    """Return the hot water mode (16.8), or 0 (off) when never reported.

    Some H15 Pro Heat units never report 16.8 (found by fclairamb). A value
    seen once is kept across restarts, so a missing one is not just a sleeping
    device: there is no hot water mode that could lock the suction power.
    """
    return 0 if raw in (None, -1, "-1") else raw


def build_h15_write_plan(
    key: tuple[int, int],
    value: int,
    props: dict[tuple[int, int], Any],
    *,
    arm_bit: int | None = None,
    profile_key: str = "h15_pro_heat",
    tables: SettingsTables | None = None,
) -> dict[tuple[int, int], int]:
    """Validate a setting and preserve the app's coupled setting behavior.

    Never write status/telemetry, unknown enums, schedule encodings or H14
    controls. The arm is read-modify-write with inverted bits. "tables" are the
    model's own settings, when they differ from the ones of its profile.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("H15 setting values must be integers")  # noqa: TRY004 -- user-facing validation
    tables = tables or PRO_HEAT_TABLES[profile_key]
    if arm_bit is not None:
        if key != (24, 1) or arm_bit not in tables.arm_modes or value not in (0, 1):
            raise ValueError("Invalid H15 lifting arm setting")
        current = _current(props, key)
        if current > 31:
            raise ValueError("Unknown H15 lifting arm encoding")
        updated = current & ~(1 << arm_bit) if value else current | (1 << arm_bit)
        return {key: updated}

    select_settings = tables.select_settings
    switch_settings = tables.switch_settings
    if key in select_settings:
        if value not in select_settings[key]:
            raise ValueError("Unsupported H15 option")
    elif key in switch_settings:
        if value not in switch_settings[key]:
            raise ValueError("Unsupported H15 switch value")
    elif key in tables.number_settings:
        minimum, maximum, step = tables.number_settings[key]
        if not minimum <= value <= maximum or (value - minimum) % step:
            raise ValueError("H15 number is outside its supported range")
    else:
        raise ValueError("This H15 property is not a writable setting")

    if key in {(1, 76), (1, 77)}:
        companion = (1, 77) if key == (1, 76) else (1, 76)
        if companion not in props or props[companion] in (None, -1, "-1"):
            if key == (1, 76) or value == 0:
                return {key: value}
            raise ValueError("Set the scheduled time before enabling a schedule")
        current = _current(props, companion)
        if companion == (1, 77):
            decode_schedule(current)
        elif current > 86340 or current % 60:
            raise ValueError("Unknown scheduled time encoding")
        return {key: value, companion: current}

    if key == (24, 1):
        current = _current(props, key)
        if current > 31:
            raise ValueError("Unknown lifting arm encoding")
        return {key: value | (current & 2)}

    if key in {(27, 2), (27, 3)} and _reported(props, (27, 1)) == 1:
        # The app refuses both while the ambient light is off.
        raise ValueError("Turn on the ambient light first")

    if key in {(1, 8), (1, 81), (1, 75), (1, 10), (1, 82), (1, 83)}:
        # Main-page PopWashDry writes six fields together. Advanced scheduling
        # writes only its own wash/dry pair. Preserve the companion preference.
        pairs = {8: 10, 10: 8, 81: 82, 82: 81, 75: 83, 83: 75}
        companion = (1, pairs[key[1]])
        if (
            tables.family == FAMILY_T16
            and companion in {(1, 8), (1, 81), (1, 75)}
            and _reported(props, companion) is None
        ):
            # Never write a mode the vacuum did not report: change drying only.
            if key[1] == 83:
                return {key: value}
            return {(1, 10): value, (1, 82): value, (1, 83): value}
        current = _current(props, companion)
        # The device may report an alias (e.g. 4 for Super-Speed drying, see
        # H15_SELECT_VALUE_ALIASES, or 4/5 wash mode on T16 where self-clean
        # is fixed to Intelligent=4). Accept it and write it back unchanged.
        aliased = H15_SELECT_VALUE_ALIASES.get(companion, {}).get(current, current)
        valid_companion = aliased in H15_SELECT_SETTINGS[companion] or (
            companion in {(1, 8), (1, 81), (1, 75)}
            and current in tables.extra_wash_modes
        )
        if not valid_companion:
            raise ValueError("Refresh the companion wash/dry mode before changing this setting")
        if key[1] in (75, 83):
            return {key: value, companion: current}
        wash = value if key[1] in (8, 81) else current
        dry = value if key[1] in (10, 82) else current
        return {(1, 8): wash, (1, 10): dry, (1, 81): wash,
                (1, 82): dry, (1, 75): wash, (1, 83): dry}

    if key in {(16, 1), (16, 2), (16, 7), (16, 8)}:
        if tables.family == FAMILY_T16:
            if key == (16, 7) and tables.cleaning_presets is None:
                return {(16, 7): value, (16, 6): 1}
            wanted = dict.fromkeys(((16, 1), (16, 2)))
            if key == (16, 7):
                preset = tables.cleaning_presets.get(value, (None, None))
                wanted = dict(zip(wanted, preset, strict=True))
            elif key in wanted:
                wanted[key] = value
            levels = {}
            for pair, level in wanted.items():
                if level is None:
                    level = _reported(props, pair)
                    if level is None:
                        # Some units never report these while custom cleaning is
                        # off. Leave the value out rather than guess it, which
                        # would overwrite the user's own setting.
                        continue
                    if level not in select_settings[pair]:
                        raise ValueError(
                            "Refresh current T16 suction and water settings first"
                        )
                levels[pair] = level
            if key == (16, 7):
                return {(16, 7): value, **levels, (16, 6): 1}
            return {**levels, (16, 7): 4, (16, 6): 1}
        if key == (16, 8) and value == 0:
            return {key: value}
        if key == (16, 8):
            hot = value
        elif (16, 8) in select_settings:
            hot = _current({(16, 8): h15_hot_water_or_off(props.get((16, 8)))}, (16, 8))
        else:
            # A model without hot water can still report a value there.
            hot = 0
        if hot not in H15_HOT_WATER_MAP:
            raise ValueError("Unknown H15 hot water setting")
        if key == (16, 1) and hot:
            raise ValueError("Suction is fixed to Gentle while hot water is enabled")
        if key == (16, 7):
            power, water = {1: (1, 2), 3: (3, 3), 4: (1 if hot else 2, 2)}[value]
            return {(16, 7): value, (16, 1): power, (16, 2): water, (16, 6): 1}
        water = value if key == (16, 2) else _current(props, (16, 2))
        power = (
            value
            if key == (16, 1)
            else 1
            if hot or key == (16, 8)
            else _current(props, (16, 1))
        )
        if water not in H15_SELECT_SETTINGS[(16, 2)] or power not in H15_SUCTION_MAP:
            raise ValueError("Refresh current H15 suction and water settings first")
        result = {(16, 1): power, (16, 2): water, (16, 7): 4, (16, 6): 1}
        if key == (16, 8):
            result[key] = value
        return result

    return {key: value}


# Decimal digits, not a binary bitfield: Sunday / Saturday ... Monday.
H15_SCHEDULE_DAYS = {0: "Sunday", 1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday", 5: "Friday", 6: "Saturday"}


def decode_schedule(value: int) -> dict[str, Any]:
    """Decode the app's decimal weekday encoding, rejecting unknown digits."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 11111111:
        raise ValueError("Unknown schedule encoding")
    digits = f"{value:08d}"
    if any(digit not in "01" for digit in digits):
        raise ValueError("Unknown schedule encoding")
    days = [day for day in H15_SCHEDULE_DAYS if (value // 10 ** (6 if day == 0 else day - 1)) % 10]
    return {"enabled": value != 0, "once": bool(value // 10000000), "days": days}


def build_schedule_day_plan(day: int, enabled: bool, props: dict[tuple[int, int], Any]) -> dict[tuple[int, int], int]:
    if day not in H15_SCHEDULE_DAYS or not isinstance(enabled, bool):
        raise ValueError("Invalid schedule weekday")
    current = _current(props, (1, 77))
    decode_schedule(current)
    seconds = _current(props, (1, 76))
    if seconds > 86340 or seconds % 60:
        raise ValueError("Unknown scheduled time encoding")
    # Selecting weekdays creates a recurring schedule, as in the app UI.
    code = current % 10000000
    power = 10 ** (6 if day == 0 else day - 1)
    code += (int(enabled) - (code // power) % 10) * power
    return {(1, 77): code, (1, 76): seconds}


H15_BUTTON_COMMANDS = {
    "start_self_clean": {"name": "Start self-cleaning", "icon": "mdi:water-sync"},
    "resume_self_clean": {"name": "Resume self-cleaning", "icon": "mdi:play"},
    "stop_self_clean": {"name": "Stop self-cleaning", "icon": "mdi:stop"},
    "start_self_dry": {"name": "Start drying", "icon": "mdi:hair-dryer"},
    "stop_self_dry": {"name": "Stop drying", "icon": "mdi:stop"},
    "reset_front_brush": {"name": "Reset roller brush life", "icon": "mdi:restart", "reset": (6, 1), "remaining": (6, 7), "maximum": (6, 6)},
    "reset_back_brush": {"name": "Reset rear brush life", "icon": "mdi:restart", "reset": (7, 1), "remaining": (7, 7), "maximum": (7, 6), "optional": True},
    "reset_filter": {"name": "Reset filter life", "icon": "mdi:restart", "reset": (19, 1), "remaining": (19, 3), "maximum": (19, 2)},
}
# 36 is the smart re-wash, which the app also shows as self-cleaning and can stop.
H15_WASH_STATES = {5, 26, 27, 28, 36, 42, 49}
H15_WASH_PAUSED_STATES = {11, 30, 31, 37, 43, 50}
H15_DRY_STATES = {6, 23, 24, 25, 32, 33, 34, 35, 12}
H15_DOCK_IDLE_STATES = {4, 7, 15}


# H15 Pro FoamWash commands, as in the app's code for this model. The states are
# those of 2.1. 32 and 33 are the drying step inside a self-cleaning cycle: the
# app stops them as a self-cleaning.
H15_FOAMWASH_BUTTON_TRANSLATION_KEYS = {
    "start_self_clean": "start_self_clean",
    "resume_self_clean": "t16_resume_self_clean",
    "stop_self_clean": "stop_self_clean",
    "start_self_dry": "start_self_dry",
    "stop_self_dry": "stop_self_dry",
    "reset_front_brush": "t16_reset_front_brush",
    "reset_filter": "t16_reset_filter",
}
H15_FOAMWASH_COMMANDS = frozenset(H15_FOAMWASH_BUTTON_TRANSLATION_KEYS)
H15_FOAMWASH_COMMAND_KEYS = {(2, 1), (1, 8), (1, 10), (3, 1), (4, 2)}
H15_FOAMWASH_WASH_STATES = {26, 27, 28, 32, 33, 36}
H15_FOAMWASH_WASH_PAUSED_STATES = {30, 31, 37}
H15_FOAMWASH_DRY_STATES = {6, 23, 24, 25, 34, 35}


def build_foamwash_command_plan(
    command: str, props: dict[tuple[int, int], Any]
) -> dict[tuple[int, int], int]:
    """Commands of the H15 Pro FoamWash."""
    if command not in H15_FOAMWASH_COMMANDS:
        raise ValueError("Unknown device command")
    meta = H15_BUTTON_COMMANDS[command]
    if "reset" in meta:
        _current(props, meta["remaining"])
        return {meta["reset"]: 1}
    state = _current(props, (2, 1))
    if command == "stop_self_clean":
        if state not in H15_FOAMWASH_WASH_STATES | H15_FOAMWASH_WASH_PAUSED_STATES:
            raise ValueError("Self-cleaning is not running")
        return {(1, 1): 0}
    if command == "stop_self_dry":
        if state not in H15_FOAMWASH_DRY_STATES:
            raise ValueError("Drying is not running")
        return {(1, 2): 0}
    if (_reported(props, (4, 2)) or 0) > 0:
        raise ValueError("Resolve the device fault before starting or resuming a task")
    if command == "resume_self_clean":
        if state in H15_FOAMWASH_WASH_PAUSED_STATES:
            return {(1, 1): 1}
        if state != 11:
            raise ValueError("Self-cleaning is not paused")
        # 11 (seen with an empty clean water tank): the app sends the mode again.
    elif state not in H15_DOCK_IDLE_STATES:
        raise ValueError("Place the idle device on its dock before starting a task")
    if command == "start_self_dry":
        if _current(props, (3, 1)) < 10:
            raise ValueError("Drying requires at least 10% battery")
        mode = _current(props, (1, 10))
        # Unlike the H15 Pro Heat, super-speed drying is 3 here, not 4.
        if mode not in {1, 2, 3}:
            raise ValueError("Unknown drying mode")
        return {(1, 2): mode}
    if _current(props, (3, 1)) < 20:
        raise ValueError("Self-cleaning requires at least 20% battery")
    mode = _current(props, (1, 8))
    if mode not in H15_SELECT_SETTINGS[(1, 8)]:
        raise ValueError("Unknown self-cleaning mode")
    return {(1, 1): mode}


def foamwash_command_settled(command: str, state: Any) -> bool:
    """Return whether the activity (2.1) shows the result of a command."""
    if command == "stop_self_clean":
        return state not in H15_FOAMWASH_WASH_STATES | H15_FOAMWASH_WASH_PAUSED_STATES
    if command == "stop_self_dry":
        return state not in H15_FOAMWASH_DRY_STATES
    if command == "start_self_dry":
        return state in H15_FOAMWASH_DRY_STATES
    return state in H15_FOAMWASH_WASH_STATES


def build_h15_command_plan(
    command: str,
    props: dict[tuple[int, int], Any],
    *,
    profile_key: str = "h15_pro_heat",
) -> dict[tuple[int, int], int]:
    """App-defined commands, separate from settings and sensor values."""
    if profile_key == "h15_foamwash":
        return build_foamwash_command_plan(command, props)
    if command not in H15_BUTTON_COMMANDS:
        raise ValueError("Unknown device command")
    tables = PRO_HEAT_TABLES[profile_key]
    if tables.commands is not None and command not in tables.commands:
        raise ValueError(f"This command is not supported on {tables.name}")
    meta = H15_BUTTON_COMMANDS[command]
    if "move" in meta:
        if tables.family == FAMILY_T16:
            raise ValueError(f"Remote movement is not supported on {tables.name}")
        if _current(props, (10, 1)) != 2:
            raise ValueError("Movement requires the device to be horizontal, as in the app")
        return {meta["move"]: 1}
    if "reset" in meta:
        _current(props, meta["remaining"])
        return {meta["reset"]: 1}
    state = _current(props, (1, 28))
    if command == "stop_self_clean":
        if state not in H15_WASH_STATES | H15_WASH_PAUSED_STATES:
            raise ValueError("Self-cleaning is not running")
        return {(1, 1): 0}
    if command == "stop_self_dry":
        if state not in H15_DRY_STATES:
            raise ValueError("Drying is not running")
        return {(1, 2): 0}
    # This is checked again after the coordinator refreshes control properties,
    # so a newly reported fault cannot be bypassed by a stale native dialog.
    if props.get((4, 2)) not in (None, -1, "-1") and _current(props, (4, 2)) > 0:
        raise ValueError("Resolve the device fault before starting or resuming a task")
    if command == "resume_self_clean":
        if state not in H15_WASH_PAUSED_STATES:
            raise ValueError("Self-cleaning is not paused")
        return {(1, 1): 1}
    if state not in H15_DOCK_IDLE_STATES:
        raise ValueError("Place the idle device on its dock before starting a task")
    if command == "start_self_clean":
        if _current(props, (3, 1)) < 20:
            raise ValueError("Self-cleaning requires at least 20% battery")
        # The cloud cache never reports the self-cleaning mode (1.8), so it is
        # usually unknown. Fall back to Auto-Adjust (4), the app default, so the
        # start button works; a known/selected mode is still used as-is.
        mode = props.get((1, 8))
        try:
            mode = int(mode)
        except (TypeError, ValueError):
            mode = None
        valid_wash_modes = set(H15_SELECT_SETTINGS[(1, 8)]) | tables.extra_wash_modes
        if mode not in valid_wash_modes:
            mode = 4
        if mode == 6 and _current(props, (3, 1)) < 25:
            raise ValueError("Steam self-cleaning requires at least 25% battery")
        return {(1, 1): mode}
    if tables.dry_command is not None:
        return {(1, 2): tables.dry_command}
    if tables.family == FAMILY_T16 and props.get((1, 10)) in (None, -1, "-1"):
        # Default to standard drying (1) if a sleeping T16 has not reported 1.10 yet.
        return {(1, 2): H15_DRY_COMMAND_VALUES[1]}
    mode = _current(props, (1, 10))
    if mode not in H15_DRY_COMMAND_VALUES:
        raise ValueError("Unknown drying mode")
    return {(1, 2): H15_DRY_COMMAND_VALUES[mode]}

H15_WARN_FIELDS = [(0, 1, {1: 'Clean water tank empty'}),
 (1, 1, {1: 'Detergent empty'}),
 (2, 3, {3: 'Self-cleaning recommended'}),
 (4, 1, {1: 'Roller brush worn'}),
 (5, 1, {}),
 (6, 1, {1: 'Filter worn'}),
 (7, 1, {1: 'Detergent replacement reminder'}),
 (8, 1, {1: 'Dirty water tank needs cleaning'}),
 (9, 1, {1: 'Low battery for automatic self-cleaning'}),
 (10, 1, {1: 'Scheduled cleaning skipped: low battery'}),
 (11, 1, {1: 'Device locked on dock'}),
 (12, 1, {1: 'Device unlocked'}),
 (13, 1, {1: 'Dock filter replacement reminder'}),
 (14, 1, {1: 'Suction brush worn'}),
 (15, 1, {1: 'Suction filter worn'}),
 (16, 1, {1: 'Dock water supply low'}),
 (17, 1, {1: 'Disposable filter reminder'})]

H15_ERROR_FIELDS = [(0, 15, {8: 'HEPA filter missing'}),
 (4,
  63,
  {1: 'Roller brush missing',
   2: 'Device fault',
   3: 'Roller brush blocked',
   4: 'Roller brush blocked',
   5: 'Roller brush blocked',
   6: 'Roller brush blocked',
   7: 'Roller brush blocked',
   21: 'Roller brush missing',
   23: 'Roller brush blocked',
   24: 'Roller brush blocked',
   25: 'Roller brush blocked',
   26: 'Roller brush blocked',
   27: 'Roller brush blocked',
   41: 'Roller brush missing',
   43: 'Roller brush blocked',
   44: 'Roller brush blocked',
   45: 'Roller brush blocked',
   46: 'Roller brush blocked',
   47: 'Roller brush blocked'}),
 (10, 1, {}),
 (11, 1, {1: 'Dirty water tank missing'}),
 (12, 1, {1: 'Dirty water tank full'}),
 (13, 7, {}),
 (16, 15, {}),
 (20, 1, {}),
 (21, 1, {}),
 (22, 1, {}),
 (23, 1, {1: 'Clean water tank empty'}),
 (24, 1, {1: 'Vacuum tube blocked'}),
 (25, 1, {1: 'Dock sewage cover open'}),
 (26, 1, {1: 'Dock tube blocked'}),
 (27, 1, {}),
 (28, 1, {1: 'Dirty water tank blocked'}),
 (29, 1, {}),
 (30, 1, {1: 'Device fault'}),
 (31, 1, {})]


H15_ALERT_BINARY_SENSORS = []
for _kind, _piid, _fields in [("warn", 1, H15_WARN_FIELDS), ("error", 2, H15_ERROR_FIELDS)]:
    for _shift, _mask, _labels in _fields:
        for _label in dict.fromkeys(_labels.values()):
            _values = tuple(value for value, label in _labels.items() if label == _label)
            H15_ALERT_BINARY_SENSORS.append({
                "key": f"h15_{_kind}_{_shift}_{_values[0]}", "name": _label,
                "data_key": f"4.{_piid}", "shift": _shift,
                "field_mask": _mask, "field_values": _values,
            })


def decode_h15_alerts(value: Any, fields: list) -> list[str] | None:
    try:
        raw = int(value)
        if isinstance(value, bool) or raw < 0 or raw != float(value):
            return None
    except (ValueError, TypeError, OverflowError):
        return None
    return list(dict.fromkeys(labels[(raw >> shift) & mask] for shift, mask, labels in fields if (raw >> shift) & mask in labels))


H15_PROPERTY_META[(4, 1)].update(name="Warnings", decoder="warnings")
H15_PROPERTY_META[(4, 2)].update(name="Errors", decoder="errors")
H15_PROPERTY_META[(25, 1)].update(name="Default hot water temperature", confidence="plugin", value_map={1: "Mild", 2: "Standard", 3: "Thermal"})
H15_PROPERTY_META[(1, 76)].update(name="Scheduled wash and dry time", confidence="plugin", note="Seconds after midnight on the device's configured timezone.")
H15_PROPERTY_META[(1, 77)].update(name="Scheduled wash and dry repeat", confidence="plugin", decoder="schedule", note="Decimal weekday digits; leading 1 denotes a once-only task.")


# w2449e enables the two-direction control page (isSupportControlS), while
# six-direction robot control remains disabled (isSupportControl=false).
H15_BUTTON_COMMANDS.update({
    "move_forward": {"name": "Move forward briefly", "icon": "mdi:arrow-up", "move": (100, 1)},
    "move_backward": {"name": "Move backward briefly", "icon": "mdi:arrow-down", "move": (100, 2)},
})
for _key in [(100, 1), (100, 2)]:
    H15_PROPERTY_META[_key]["note"] = "w2449e isSupportControlS=true: forward/back while horizontal (10.1=2). HA buttons send a bounded 0.3 s pulse with an explicit stop."
H15_PROPERTY_META[(4, 1)]["note"] = "App SoakWashWarnInfo49 warning table, selected by w2449e warnVersion=2; raw value retained."
H15_PROPERTY_META[(4, 2)]["note"] = "App SoakWashWarnInfo49 error table, selected by w2449e warnVersion=2; raw value retained."
H15_PROPERTY_META[(1, 1)]["note"] = "Self-clean command: 0 stop; 1 resume; start uses selected H15 wash mode 2/3/4. Not a writable sensor."
H15_PROPERTY_META[(1, 2)]["note"] = "Dry command: 0 stop; High-Speed setting 1 sends 1; Super-Speed setting 3 sends 4. Not a writable sensor."
H15_PROPERTY_META[(4, 83)] = {"name": "Raw 4.83", "confidence": "unmapped", "diagnostic": True, "icon": "mdi:code-tags", "note": "Reported as -1 in the 2026-10-07 tank-removal snapshot. No tank meaning can be inferred."}
H15_TARGETED_KEYS = tuple(dict.fromkeys((*H15_TARGETED_KEYS, (4, 83))))


# w2449e holdPluginVoiceType=4 selects DATA_VOICE4, not the common default list.
H15_VOICE_LANGUAGE_MAP = {2: "English", 3: "German", 4: "French", 6: "Italian", 7: "Spanish", 16: "Dutch", 17: "Portuguese"}
# w2449n has holdPluginVoiceType=13 (DATA_VOICE13); see MODEL_VARIANTS in models.py.
DETERGENT_RATIO_KEY = (1, 67)
H15_VOICE_LANGUAGE_MAP_N = {2: "English", 15: "Polish", 20: "Swedish", 21: "Norwegian"}
H15_SELECT_SETTINGS[(1, 17)] = H15_VOICE_LANGUAGE_MAP
H15_CONTROL_KEYS.add((1, 17))
H15_PROPERTY_META[(1, 17)].update(value_map=H15_VOICE_LANGUAGE_MAP, confidence="plugin", note="VoiceSettingPage: select an installed voice ID with set_properties. The list depends on the model (DATA_VOICE4 for w2449e, DATA_VOICE13 for w2449n); physical verification pending.")
H15_PROPERTY_META[(1, 14)]["note"] = "VoiceSettingPage app slider uses 0/30/60. HA writes these app-supported levels; exact raw telemetry is retained."
H15_PROPERTY_META[(1, 53)].update(name="Total working time", unit="min", device_class="duration", note="CleanLog displays PropTotalTime / 60 as hours, so this property is minutes.")
H15_PROPERTY_META[(1, 55)].update(name="Start time", device_class="timestamp", timestamp=True, note="CleanLog converts PropStartTime seconds to milliseconds (value * 1000).")
for _key, _name in [((1, 56), "Self-drying task duration"), ((1, 57), "Self-cleaning task duration")]:
    H15_PROPERTY_META[_key].update(name=_name, unit="s", device_class="duration", note="StatusUtil divides this task duration by 60 for minutes and combines it with progress. This is not a lifetime cumulative counter.")
for _key, _name in [((1, 29), "Self-cleaning progress"), ((1, 30), "Self-drying progress")]:
    H15_PROPERTY_META[_key].update(name=_name, unit="%", state_class="measurement", note="StatusUtil uses (100 - progress) / 100 to estimate remaining task duration.")


# Every writable wash/dry mode is a select, including return/schedule aliases.
# The app synchronizes the three copies when a preference changes.
for _mode_key in [(1, 81), (1, 75)]:
    H15_SELECT_SETTINGS[_mode_key] = dict(H15_SELECT_SETTINGS[(1, 8)])
    H15_PROPERTY_META[_mode_key]["value_map"] = dict(H15_SELECT_SETTINGS[(1, 8)])
for _mode_key in [(1, 82), (1, 83)]:
    H15_SELECT_SETTINGS[_mode_key] = dict(H15_DRY_MODE_MAP)
    H15_PROPERTY_META[_mode_key]["value_map"] = dict(H15_DRY_MODE_MAP)

# A dropdown can select any of the 16 valid combinations of arm modes;
# individual switches remain available, and reserved bit 1 is preserved.
H15_SELECT_SETTINGS[(24, 1)] = {}
for _combination in range(16):
    _enabled = [name for index, (bit, name) in enumerate(H15_ARM_MODES.items()) if _combination & (1 << index)]
    _wire_value = sum(1 << bit for index, bit in enumerate(H15_ARM_MODES) if not _combination & (1 << index))
    H15_SELECT_SETTINGS[(24, 1)][_wire_value] = "All modes" if len(_enabled) == 4 else " + ".join(_enabled) if _enabled else "None"
H15_PROPERTY_META[(24, 1)]["name"] = "Lifting arm modes"
H15_CONTROL_KEYS.update(H15_SELECT_SETTINGS)
T16_SELECT_SETTINGS: dict[tuple[int, int], dict[int, str]] = {
    (16, 7): T16_CLEANING_MODE_MAP,
    (16, 1): H15_SUCTION_MAP,
    (16, 2): {2: "Standard", 3: "High"},
    (1, 10): H15_DRY_MODE_MAP,
    (1, 67): T16_DETERGENT_MODE_MAP,
    (1, 77): H15_SELECT_SETTINGS[(1, 77)],
    (1, 17): H15_VOICE_LANGUAGE_MAP,
    (1, 82): dict(H15_DRY_MODE_MAP),
    (1, 83): dict(H15_DRY_MODE_MAP),
}
T16_PRIMARY_SELECT_KEYS: set[tuple[int, int]] = {
    (16, 7),
    (16, 1),
    (16, 2),
    (1, 10),
    (1, 67),
    (1, 77),
    (1, 17),
}
T16_CONTROL_KEYS = (
    set(T16_SELECT_SETTINGS) | set(T16_SWITCH_SETTINGS) | set(H15_NUMBER_SETTINGS)
)
# Priority live-read keys for T16 Pro Heat, grouped cleanly by service without
# optional/diagnostic probe SIIDs (7, 13, 20, 21, 22, 100) or real-time status
# keys (1.28, 2.1) so background multi-chunk reads never overwrite live MQTT
# work-state transitions.
T16_LIVE_CONTROL_KEYS: tuple[tuple[int, int], ...] = (
    (1, 4), (1, 7), (1, 8), (1, 9), (1, 10), (1, 14), (1, 17),
    (1, 67), (1, 75), (1, 76), (1, 77), (1, 81), (1, 82), (1, 83),
    (3, 1), (4, 1), (4, 2), (4, 6),
    (6, 6), (6, 7), (19, 2), (19, 3),
    (16, 1), (16, 2), (16, 6), (16, 7),
)
T16_SETTING_TRANSLATION_KEYS: dict[tuple[int, int], str] = {
    (1, 7): "auto_backwash",
    (1, 9): "auto_dry_switch",
    (1, 4): "auto_mix_detergent",
    (16, 6): "custom_switch",
    (1, 3): "light_control",
    (1, 87): "balance_boost",
    (27, 1): "ambient_light",
    (27, 2): "ambient_light_effect",
    (27, 3): "ambient_light_brightness",
    (1, 8): "t16_self_clean_mode",
    (23, 1): "power_wheel",
    (16, 7): "t16_cleaning_mode",
    (16, 1): "t16_suction",
    (16, 2): "t16_water_level",
    (1, 10): "t16_drying_mode",
    (1, 67): "t16_detergent_ratio",
    (1, 77): "t16_schedule",
    (1, 17): "t16_voice_language",
    (1, 76): "t16_schedule_time",
    (1, 14): "h15_volume",
}
# The T16 names of these two, as in the app: when the vacuum is put back on its
# dock, and after each self-cleaning.
T16_FAMILY_TRANSLATION_KEYS: dict[tuple[int, int], str] = {
    **T16_SETTING_TRANSLATION_KEYS,
    (1, 7): "t16_auto_self_clean",
    (1, 9): "t16_auto_brush_drying",
}
T16_SELECT_OPTIONS: dict[tuple[int, int], dict[int, str]] = {
    (16, 7): {1: "eco", 8: "wood_floor", 4: "personalized"},
    (16, 1): {1: "gentle", 2: "standard", 3: "strong"},
    (16, 2): {2: "standard", 3: "high"},
    (1, 10): {1: "high_speed", 3: "super_speed"},
    (1, 67): {2: "intelligent", 4: "high", 5: "normal", 6: "gentle"},
    (1, 77): {
        0: "off",
        10000000: "once",
        1111111: "whole_week",
        11111: "weekday",
        1100000: "weekends",
    },
    (1, 17): {
        2: "english",
        3: "german",
        4: "french",
        6: "italian",
        7: "spanish",
        16: "dutch",
        17: "portuguese",
    },
}
# T16 Pro Steam (w2619e): the T16 Pro Heat settings plus Turbo cleaning, a
# Smart / Steam self-cleaning choice, wheel traction and the brush head light.
# Values compared with the app on a real device (issue #17): 1.8 = 4 / 6,
# 16.7 = 3 / 4 / 8, 23.1 = 0 / 1, 1.3 = 1 while the light is on.
# Balance boost (1.87) and the ambient light (27.1 - 27.3) come from the app's
# own code for this model; they are not checked on a device yet.
T16_STEAM_SELECT_SETTINGS: dict[tuple[int, int], dict[int, str]] = {
    **T16_SELECT_SETTINGS,
    (16, 7): {
        1: "Eco Mode",
        3: "Turbo Mode",
        8: "Wood Floor Care Mode",
        4: "Personalized Mode",
    },
    (1, 8): {4: "Smart", 6: "Steam"},
    (23, 1): H15_SELECT_SETTINGS[(23, 1)],
    (27, 2): {0: "Vibrant", 1: "Elegant", 2: "Tranquil"},
}
T16_STEAM_SELECT_OPTIONS: dict[tuple[int, int], dict[int, str]] = {
    **T16_SELECT_OPTIONS,
    (16, 7): {1: "eco", 3: "turbo", 8: "wood_floor", 4: "personalized"},
    (1, 8): {4: "smart", 6: "steam"},
    (23, 1): {1: "light", 0: "balanced", 2: "strong"},
    (27, 2): {0: "vibrant", 1: "elegant", 2: "tranquil"},
}
T16_STEAM_SWITCH_SETTINGS: dict[tuple[int, int], tuple[int, int]] = {
    **T16_SWITCH_SETTINGS,
    (1, 3): (1, 0),
    (1, 87): (1, 0),
    # Inverted: 0 = on.
    (27, 1): (0, 1),
}
# Settings this vacuum never pushes through MQTT (issue #17): asked first, in one
# request.
T16_STEAM_UNPUSHED_KEYS: tuple[tuple[int, int], ...] = (
    (1, 3), (1, 8), (1, 9), (1, 87), (23, 1), (27, 1), (27, 2), (27, 3),
)
T16_STEAM_NUMBER_SETTINGS: dict[tuple[int, int], tuple[int, int, int]] = {
    **H15_NUMBER_SETTINGS,
    (27, 3): (0, 100, 1),
}
for _key, _name, _icon in (
    ((1, 87), "Balance boost", "mdi:human-cane"),
    ((27, 1), "Ambient light", "mdi:led-strip-variant"),
    ((27, 2), "Ambient light effect", "mdi:palette"),
    ((27, 3), "Ambient light brightness", "mdi:brightness-6"),
):
    H15_PROPERTY_META[_key] = {
        "name": _name,
        "icon": _icon,
        "confidence": "plugin",
        "note": "T16 Pro Steam (w2619e) only.",
    }
T16_BUTTON_TRANSLATION_KEYS: dict[str, str] = {
    "resume_self_clean": "t16_resume_self_clean",
    "reset_front_brush": "t16_reset_front_brush",
    "reset_back_brush": "t16_reset_back_brush",
    "reset_filter": "t16_reset_filter",
}
T16_ALERT_TRANSLATION_KEYS: dict[str, str] = {
    "h15_warn_0_1": "clean_water_empty",
    "h15_warn_1_1": "detergent_empty",
    "h15_warn_2_3": "needs_self_clean",
    "h15_warn_4_1": "t16_brush_worn",
    "h15_warn_6_1": "t16_filter_worn",
    "h15_warn_7_1": "t16_detergent_replace",
    "h15_warn_8_1": "dirty_tank_not_clean",
    "h15_error_11_1": "dirty_tank_missing",
    "h15_error_12_1": "dirty_tank_full",
    "h15_error_28_1": "t16_dirty_tank_blocked",
}
T16_SENSOR_TRANSLATION_KEYS: dict[tuple[int, int], str] = {
    (3, 1): "battery",
    (1, 28): "t16_work_state",
    (1, 29): "t16_self_clean_progress",
    (1, 30): "t16_self_dry_progress",
    (1, 53): "total_time",
    (1, 54): "total_clean_count",
    (1, 55): "start_time",
    (1, 56): "total_time_self_dry",
    (1, 57): "total_time_self_clean",
    (4, 1): "warn",
    (4, 2): "error",
    (4, 6): "t16_dirty_tank_status",
    (6, 7): "front_brush_left",
    (7, 7): "t16_back_brush_left",
    (19, 3): "filter_left",
}
T16_WORK_STATE_KEYS: dict[int, str] = {
    1: "mopping", 2: "offline", 3: "standby", 4: "charging",
    5: "self_cleaning", 6: "drying", 7: "sleeping", 8: "vacuuming",
    9: "adding_water", 10: "mopping_paused", 11: "self_cleaning_paused",
    12: "drying_paused", 13: "ota_updating", 14: "voice_upgrading",
    15: "charging_complete", 16: "mopping", 17: "mopping", 18: "mopping",
    19: "mopping", 20: "mopping", 21: "mopping", 22: "mopping",
    23: "drying", 24: "drying", 25: "drying", 26: "self_cleaning",
    27: "self_cleaning", 28: "self_cleaning", 29: "vacuuming_paused",
    30: "self_cleaning_paused", 31: "self_cleaning_paused", 32: "drying",
    33: "drying", 34: "smart_drying", 35: "moisture_protection",
    36: "smart_rewash", 37: "self_cleaning_paused", 40: "mopping",
    41: "mopping", 42: "hot_self_cleaning", 43: "self_cleaning_paused",
    47: "mopping", 49: "steam_self_cleaning", 50: "self_cleaning_paused",
    51: "mopping", 52: "mopping",
}
T16_WORK_STATE_OPTIONS: tuple[str, ...] = tuple(
    dict.fromkeys((*T16_WORK_STATE_KEYS.values(), "other"))
)
T16_DIRTY_TANK_STATUS_KEYS: dict[int, str] = {0: "normal", 81: "full"}
T16_DIRTY_TANK_STATUS_OPTIONS: tuple[str, ...] = ("normal", "full", "other")
H15_PROPERTY_META[(1, 28)]["name"] = "Work state"
H15_PROPERTY_META[(1, 6)].update(name="Altitude setting raw", confidence="plugin", value_map={0: "Standard altitude", 1: "High altitude"}, note="DeviceLocationPage writes PropHighLevelMode based on selected city ASL. w2449e holdPluginEnableLocation=false; not a user cleaning-mode selector.")
H15_PROPERTY_META[(4, 6)].update(name="Dirty water tank status", confidence="confirmed", value_map={0: "Normal", 81: "Full"}, note="H15-only live comparison: raw 81 coincided with the app's Used water tank is full alert and error bit 4096; the 2026-10-08 export after the alert cleared returned raw 0. Other raw values remain unknown; this is a state, not a percentage.")
H15_PROPERTY_META[(4, 2)]["note"] += " Live-confirmed 2026-10-07: raw 4096 matches app Used water tank is full."
for _alert in H15_ALERT_BINARY_SENSORS:
    _alert["confidence"] = "confirmed" if _alert["data_key"] == "4.2" and _alert["shift"] == 12 and _alert["field_values"] == (1,) else "plugin"


# Only display useful telemetry in the device Sensors card. Other raw fields
# remain available as optional diagnostics without altering property mappings.
H15_GENERAL_SENSOR_KEYS = {(3, 1), (1, 28), (1, 29), (1, 30),
                           (1, 53), (1, 54), (1, 55), (1, 56), (1, 57)}
H15_MAINTENANCE_SENSOR_KEYS = {(4, 1), (4, 2), (4, 6), (6, 7), (7, 7), (19, 3)}


def h15_sensor_is_optional(key: tuple[int, int]) -> bool:
    """Keep unresolved/duplicate readings out of the main device cards."""
    return key not in H15_GENERAL_SENSOR_KEYS | H15_MAINTENANCE_SENSOR_KEYS


# The app presents one wash/dry choice while internally synchronizing copies.
H15_PRIMARY_SELECT_KEYS = set(H15_SELECT_SETTINGS) - {(1, 75), (1, 81), (1, 82), (1, 83), (24, 1), (25, 1)}

# Separate entities only for tank, wear and routine maintenance indicators.
# All other decoded warnings/errors remain on the aggregate alert sensors.
# "Clean water tank empty" (h15_warn_0_1) also covers the fault h15_error_23_1.
H15_PRIMARY_ALERT_KEYS = {"h15_warn_0_1", "h15_warn_1_1", "h15_warn_2_3",
                          "h15_warn_4_1", "h15_warn_6_1", "h15_warn_7_1", "h15_warn_8_1",
                          "h15_error_11_1", "h15_error_12_1", "h15_error_28_1"}


# ---------------------------------------------------------------------------
# App-verified display mappings for dreame.hold.w2449e (H15 Pro Heat).
# Source: Dreamehome RN plugin dreame.vacuum.common versionCode 1240 with the
# w2449e resource config, executed against a simulated device so every value
# below is exactly what the official app derives from the raw property.
# ---------------------------------------------------------------------------

# PopParamList.dryTitleMap: 1/2 = High-Speed, 3/4 = Super-Speed. The app
# writes 4 for Super-Speed (drySetValueMap 3 -> 4), so the device can report 4.
H15_DRY_MODE_VALUE_MAP = {1: "High-Speed Drying", 2: "High-Speed Drying", 3: "Super-Speed Drying", 4: "Super-Speed Drying"}
# PopParamList.drySetValueMap: value sent to the (1, 2) dry command.
H15_DRY_COMMAND_VALUES = {1: 1, 2: 2, 3: 4, 4: 4}
for _mode_key in [(1, 10), (1, 82), (1, 83)]:
    H15_PROPERTY_META[_mode_key]["value_map"] = dict(H15_DRY_MODE_VALUE_MAP)
# Raw values that the selects show as an equivalent option (no duplicate options).
H15_SELECT_VALUE_ALIASES: dict[tuple[int, int], dict[int, int]] = {
    _mode_key: {2: 1, 4: 3} for _mode_key in [(1, 10), (1, 82), (1, 83)]
}

# CustomWashSetting.getCleanWaterTitleMap with correctPropCleanWater=true.
H15_WATER_LEVEL_MAP.update({1: "Slightly dry", 2: "Standard", 3: "High"})
H15_PROPERTY_META[(16, 2)]["value_map"] = dict(H15_WATER_LEVEL_MAP)

# PopParamList.selfCleanTextMap applies to all three wash-mode copies
# (washDryKeyMap: 1.8 / 1.81 / 1.75).
H15_SELF_CLEAN_MODE_MAP.update({2: "Standard Immersive Self-Cleaning", 3: "Deep-Clean Immersive Self-Cleaning",
                                4: "Smart Self-Cleaning", 5: "Hot Wash Self-Cleaning"})
for _mode_key in [(1, 8), (1, 75), (1, 81)]:
    H15_PROPERTY_META[_mode_key]["value_map"] = dict(H15_SELF_CLEAN_MODE_MAP)

# StatusUtil.getStatusText for every WorkMode (1.28), as shown in the app.
# H15_WORK_MODE_MAP keeps the internal WorkMode names (vacuum attributes).
H15_WORK_STATE_APP_TEXT: dict[int, str] = {
    1: "Mop in progress", 2: "Offline", 3: "Standby", 4: "Charging",
    5: "Self-cleaning with hot water in progress", 6: "Drying", 7: "Sleeping",
    8: "Vacuuming", 9: "Adding clean water", 10: "Floor washing paused",
    11: "Self-cleaning paused", 12: "Drying paused", 13: "OTA is being updated",
    14: "Voice package is being upgraded", 15: "Charging Complete",
    16: "Mop in progress", 17: "Mop in progress", 18: "Mop in progress",
    19: "Mop in progress", 20: "Mop in progress", 21: "Mop in progress",
    22: "Mop in progress", 23: "Drying", 24: "Drying", 25: "Drying",
    26: "Self-cleaning with hot water in progress",
    27: "Self-cleaning with hot water in progress",
    28: "Self-cleaning with hot water in progress", 29: "Vacuuming paused",
    30: "Self-cleaning paused", 31: "Self-cleaning paused", 32: "Drying",
    33: "Drying", 34: "Smart drying in progress",
    35: "Smart moisture protection in progress", 36: "Smart re-wash in progress",
    37: "Self-cleaning paused", 40: "Mop in progress", 41: "Mop in progress",
    42: "Hot wash self-cleaning in progress", 43: "Hot wash self-cleaning paused",
    47: "Mop in progress", 49: "Self-cleaning with steam in progress",
    50: "Self-cleaning paused", 51: "Mop in progress", 52: "Mop in progress",
}
H15_PROPERTY_META[(1, 28)]["value_map"] = dict(H15_WORK_STATE_APP_TEXT)
H15_PROPERTY_META[(1, 28)]["note"] = "Display text from Dreamehome StatusUtil.getStatusText (w2449e). Internal WorkMode name is exposed as the vacuum work_mode attribute."


# Families share one engine, the same entities and the same registry cleanups;
# the models of a family differ only by the tables below.
FAMILY_H15 = "h15"
FAMILY_T16 = "t16"


@dataclass(frozen=True, eq=False)
class SettingsTables:
    """Settings a Pro Heat model accepts, and the values it uses for them."""

    family: str
    name: str
    select_settings: dict[tuple[int, int], dict[int, str]]
    primary_select_keys: set[tuple[int, int]]
    switch_settings: dict[tuple[int, int], tuple[int, int]]
    # Settings kept across restarts, so controls stay known while sleeping.
    control_keys: set[tuple[int, int]]
    # Translated option keys, used instead of the select_settings labels.
    select_options: dict[tuple[int, int], dict[int, str]]
    # Settings read from the device itself first (empty: no priority list).
    live_control_keys: tuple[tuple[int, int], ...] = ()
    # Self-cleaning modes (1.8) the device may report on top of the H15 ones.
    extra_wash_modes: frozenset[int] = frozenset()
    # (suction, water) written with a cleaning mode (16.7) by the T16 family;
    # None keeps the current value. No table: only the mode itself is written.
    cleaning_presets: dict[int, tuple[int | None, int | None]] | None = None
    # Ask the device for a setting a few seconds after writing it.
    read_back: bool = False
    # Value that starts drying (1.2) whatever the drying mode; None follows it.
    dry_command: int | None = None
    # Raw (minimum, maximum, step) of the number settings.
    number_settings: dict[tuple[int, int], tuple[int, int, int]] = field(
        default_factory=lambda: H15_NUMBER_SETTINGS
    )
    # Bits of the lifting arm (24.1); 0 = the arm is used in that mode.
    arm_modes: dict[int, str] = field(default_factory=lambda: H15_ARM_MODES)
    # Translation keys of the setting entities. None: English names (H15 Pro Heat).
    translation_keys: dict[tuple[int, int], str] = field(default_factory=dict)
    # Commands of H15_BUTTON_COMMANDS the model has; None: all of them.
    commands: frozenset[str] | None = None


# H15 Pro FoamWash (w2515e): settings compared with the app one by one on a real
# device (issue #19), values and write batches from the app's code for this model.
# It has no hot water, traction or ambient light setting there.
H15_FOAMWASH_SELECT_OPTIONS: dict[tuple[int, int], dict[int, str]] = {
    (16, 7): {1: "quiet", 4: "personalized"},
    (16, 1): T16_SELECT_OPTIONS[(16, 1)],
    (16, 2): T16_SELECT_OPTIONS[(16, 2)],
    (1, 8): {4: "smart", 2: "standard", 3: "deep"},
    (1, 10): T16_SELECT_OPTIONS[(1, 10)],
    (1, 67): T16_SELECT_OPTIONS[(1, 67)],
    (26, 3): {2: "low", 3: "medium", 4: "high"},
    (1, 77): T16_SELECT_OPTIONS[(1, 77)],
    (1, 17): {**T16_SELECT_OPTIONS[(1, 17)], 26: "turkish"},
}
H15_FOAMWASH_SWITCH_SETTINGS: dict[tuple[int, int], tuple[int, int]] = {
    (16, 6): (1, 0),
    (1, 84): (0, 1),
    (1, 7): (0, 1),
    (1, 9): (0, 1),
    (26, 1): (0, 1),
    # The opposite of the H15 Pro Heat.
    (26, 2): (1, 0),
}
H15_FOAMWASH_ARM_MODES: dict[int, str] = {0: "smart", 1: "turbo", 2: "suction", 4: "custom"}
H15_PROPERTY_META[(1, 84)] = {
    "name": "Cleaning solution injection",
    "icon": "mdi:chart-bubble",
    "confidence": "confirmed",
    "note": "H15 Pro FoamWash (w2515e) only: 0 = on.",
}


# H15 Pro (w2448e): values and write batches from the app's code for this model,
# compared with captures of a real device for suction, water, drying, custom mode
# and auto rinse. Left out: hot water, smart drying, detergent ratio and light,
# which the app does not show, and traction, which the vacuum refused.
H15_PRO_SELECT_OPTIONS: dict[tuple[int, int], dict[int, str]] = {
    (16, 7): H15_FOAMWASH_SELECT_OPTIONS[(16, 7)],
    (16, 1): T16_SELECT_OPTIONS[(16, 1)],
    (16, 2): T16_SELECT_OPTIONS[(16, 2)],
    (1, 8): H15_FOAMWASH_SELECT_OPTIONS[(1, 8)],
    (1, 10): T16_SELECT_OPTIONS[(1, 10)],
    (1, 77): T16_SELECT_OPTIONS[(1, 77)],
    (1, 17): T16_SELECT_OPTIONS[(1, 17)],
}
H15_PRO_SWITCH_SETTINGS: dict[tuple[int, int], tuple[int, int]] = {
    (16, 6): (1, 0),
    (1, 7): (0, 1),
    (1, 9): (0, 1),
}


# Keyed by profile key (see models.py).
PRO_HEAT_TABLES: dict[str, SettingsTables] = {
    "h15_pro_heat": SettingsTables(
        family=FAMILY_H15,
        name="H15",
        select_settings=H15_SELECT_SETTINGS,
        primary_select_keys=H15_PRIMARY_SELECT_KEYS,
        switch_settings=H15_SWITCH_SETTINGS,
        control_keys=H15_CONTROL_KEYS,
        select_options={},
    ),
    "h15_pro": SettingsTables(
        family=FAMILY_H15,
        name="H15 Pro",
        select_settings=H15_PRO_SELECT_OPTIONS,
        primary_select_keys=set(H15_PRO_SELECT_OPTIONS),
        switch_settings=H15_PRO_SWITCH_SETTINGS,
        control_keys=(
            set(H15_PRO_SELECT_OPTIONS)
            | set(H15_PRO_SWITCH_SETTINGS)
            | set(H15_NUMBER_SETTINGS)
            # Copies of the self-cleaning and drying modes, and the lifting arm.
            | {(1, 75), (1, 81), (1, 82), (1, 83), (24, 1)}
        ),
        select_options=H15_PRO_SELECT_OPTIONS,
        read_back=True,
        # The same arm modes as the FoamWash in the app's code.
        arm_modes=H15_FOAMWASH_ARM_MODES,
        translation_keys=T16_SETTING_TRANSLATION_KEYS,
        # A single roller brush, and no remote movement.
        commands=H15_FOAMWASH_COMMANDS,
    ),
    "h15_foamwash": SettingsTables(
        family=FAMILY_H15,
        name="H15 Pro FoamWash",
        select_settings=H15_FOAMWASH_SELECT_OPTIONS,
        primary_select_keys=set(H15_FOAMWASH_SELECT_OPTIONS),
        switch_settings=H15_FOAMWASH_SWITCH_SETTINGS,
        control_keys=(
            set(H15_FOAMWASH_SELECT_OPTIONS)
            | set(H15_FOAMWASH_SWITCH_SETTINGS)
            | set(H15_NUMBER_SETTINGS)
            # Copies of the self-cleaning and drying modes, and the lifting arm.
            | {(1, 75), (1, 81), (1, 82), (1, 83), (24, 1)}
        ),
        select_options=H15_FOAMWASH_SELECT_OPTIONS,
        read_back=True,
        arm_modes=H15_FOAMWASH_ARM_MODES,
        translation_keys={
            **T16_SETTING_TRANSLATION_KEYS,
            (26, 1): "smart_drying",
            (26, 2): "smart_moisture_protection",
            (26, 3): "moisture_sensitivity",
            (1, 84): "cleaning_solution_injection",
        },
    ),
    "t16_pro_heat": SettingsTables(
        family=FAMILY_T16,
        name="T16 Pro Heat",
        translation_keys=T16_FAMILY_TRANSLATION_KEYS,
        select_settings=T16_SELECT_SETTINGS,
        primary_select_keys=T16_PRIMARY_SELECT_KEYS,
        switch_settings=T16_SWITCH_SETTINGS,
        control_keys=T16_CONTROL_KEYS,
        select_options=T16_SELECT_OPTIONS,
        live_control_keys=T16_LIVE_CONTROL_KEYS,
        extra_wash_modes=frozenset({4, 5}),
        cleaning_presets={1: (1, 2), 8: (None, 2)},
    ),
    "t16_pro_steam": SettingsTables(
        family=FAMILY_T16,
        name="T16 Pro Steam",
        translation_keys=T16_FAMILY_TRANSLATION_KEYS,
        select_settings=T16_STEAM_SELECT_SETTINGS,
        primary_select_keys=T16_PRIMARY_SELECT_KEYS | {(1, 8), (23, 1), (27, 2)},
        switch_settings=T16_STEAM_SWITCH_SETTINGS,
        control_keys=(
            set(T16_STEAM_SELECT_SETTINGS)
            | set(T16_STEAM_SWITCH_SETTINGS)
            | set(T16_STEAM_NUMBER_SETTINGS)
        ),
        select_options=T16_STEAM_SELECT_OPTIONS,
        live_control_keys=(
            *T16_STEAM_UNPUSHED_KEYS,
            *(key for key in T16_LIVE_CONTROL_KEYS if key not in T16_STEAM_UNPUSHED_KEYS),
        ),
        extra_wash_modes=frozenset({4, 6}),
        # The app left suction and water unchanged when switching modes.
        cleaning_presets=None,
        # Settings reported as not working, and never pushed through MQTT.
        read_back=True,
        # As in the app for this model, which never sends another value.
        dry_command=2,
        number_settings=T16_STEAM_NUMBER_SETTINGS,
    ),
}
