"""Every translation_key used by the entity platforms must exist in the
translation files, otherwise the entity shows up unnamed in HA."""
import json
from pathlib import Path

import pytest

from custom_components.dreame_wet_dry_vacuum.const import (
    ALERT_BINARY_SENSORS,
    CONSUMABLE_SENSORS,
    H15_FOAMWASH_ARM_MODES,
    H15_FOAMWASH_BINARY_PROPS,
    H15_FOAMWASH_BUTTON_TRANSLATION_KEYS,
    H15_FOAMWASH_DETERGENT,
    H15_FOAMWASH_SELECT_OPTIONS,
    H15_FOAMWASH_SWITCH_SETTINGS,
    H15_MIX_STATUS,
    H15_SCHEDULE_DAYS,
    KNOWN_BINARY_PROPS,
    KNOWN_BUTTON_PROPS,
    KNOWN_MQTT_PROPS,
    KNOWN_NUMBER_PROPS,
    KNOWN_SELECT_PROPS,
    KNOWN_SWITCH_PROPS,
    KNOWN_TIME_PROPS,
    PRO_HEAT_TABLES,
    T16_ALERT_TRANSLATION_KEYS,
    T16_BUTTON_TRANSLATION_KEYS,
    T16_DIRTY_TANK_STATUS_OPTIONS,
    T16_FAMILY_TRANSLATION_KEYS,
    T16_SENSOR_TRANSLATION_KEYS,
    T16_SETTING_TRANSLATION_KEYS,
    T16_STEAM_SELECT_OPTIONS,
    T16_STEAM_SWITCH_SETTINGS,
    T16_WORK_STATE_OPTIONS,
)

FOAMWASH_NAMES = PRO_HEAT_TABLES["h15_foamwash"].translation_keys

COMPONENT = Path(__file__).parent.parent / "custom_components" / "dreame_wet_dry_vacuum"

# {platform: set of translation_keys the code will request}
EXPECTED: dict[str, set[str]] = {
    "sensor": {m["key"] for m in KNOWN_MQTT_PROPS.values()}
    | {"h15_mix_status"}
    | {f"consumable_{m['key']}" for m in (*CONSUMABLE_SENSORS, H15_FOAMWASH_DETERGENT)}
    | {f"consumable_{m['key']}_percent" for m in (*CONSUMABLE_SENSORS, H15_FOAMWASH_DETERGENT)}
    | set(T16_SENSOR_TRANSLATION_KEYS.values())
    | {
        "t16_clean_time_today",
        "t16_clean_time_week",
        "t16_clean_time_month",
        "t16_clean_sessions_week",
    },
    "binary_sensor": {"online", "charging"}
    | {m["key"] for m in KNOWN_BINARY_PROPS.values()}
    | {m["key"] for m in ALERT_BINARY_SENSORS}
    | {m["key"] for m in H15_FOAMWASH_BINARY_PROPS.values()}
    | set(T16_ALERT_TRANSLATION_KEYS.values()),
    "switch": {m["key"] for m in KNOWN_SWITCH_PROPS.values()}
    | {"t16_self_cleaning", "t16_drying"}
    | {T16_SETTING_TRANSLATION_KEYS[k] for k in T16_STEAM_SWITCH_SETTINGS if k != (1, 77)}
    | {T16_FAMILY_TRANSLATION_KEYS[k] for k in T16_STEAM_SWITCH_SETTINGS if k != (1, 77)}
    | {FOAMWASH_NAMES[k] for k in H15_FOAMWASH_SWITCH_SETTINGS}
    | {f"lifting_arm_{mode}" for mode in H15_FOAMWASH_ARM_MODES.values()}
    | {f"t16_schedule_day_{day}" for day in H15_SCHEDULE_DAYS},
    "number": {m["key"] for m in KNOWN_NUMBER_PROPS.values()}
    | {"h15_volume", "ambient_light_brightness"},
    "select": {m["key"] for m in KNOWN_SELECT_PROPS.values()}
    | {T16_SETTING_TRANSLATION_KEYS[k] for k in T16_STEAM_SELECT_OPTIONS}
    | {FOAMWASH_NAMES[k] for k in H15_FOAMWASH_SELECT_OPTIONS},
    "button": {m["key"] for m in KNOWN_BUTTON_PROPS.values()}
    | set(T16_BUTTON_TRANSLATION_KEYS.values())
    | set(H15_FOAMWASH_BUTTON_TRANSLATION_KEYS.values()),
    "time": {m["key"] for m in KNOWN_TIME_PROPS.values()} | {"t16_schedule_time"},
    "update": {"t16_firmware"},
}

TRANSLATION_FILES = [
    COMPONENT / "strings.json",
    COMPONENT / "translations" / "en.json",
    COMPONENT / "translations" / "de.json",
    COMPONENT / "translations" / "fr.json",
    COMPONENT / "translations" / "hi.json",
    COMPONENT / "translations" / "ko.json",
    COMPONENT / "translations" / "ru.json",
    COMPONENT / "translations" / "ta.json",
    COMPONENT / "translations" / "zh-Hans.json",
]


def _leaf_strings(value: dict, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], str]:
    """Collect translated strings so flow text and placeholders are checked too."""
    result = {}
    for key, item in value.items():
        nested_path = (*path, key)
        if isinstance(item, dict):
            result.update(_leaf_strings(item, nested_path))
        else:
            result[nested_path] = item
    return result


def _placeholders(text: str) -> set[str]:
    import string

    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


@pytest.mark.parametrize("path", TRANSLATION_FILES, ids=lambda p: p.name)
def test_flow_keys_and_placeholders_match_english(path: Path):
    english = _leaf_strings(
        json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))
    )
    translated = _leaf_strings(json.loads(path.read_text(encoding="utf-8")))
    assert translated.keys() == english.keys()
    for key, source in english.items():
        assert isinstance(translated[key], str) and translated[key].strip(), key
        assert _placeholders(translated[key]) == _placeholders(source), key


@pytest.mark.parametrize("path", TRANSLATION_FILES, ids=lambda p: p.name)
def test_all_translation_keys_have_names(path: Path):
    entity = json.loads(path.read_text(encoding="utf-8"))["entity"]
    for platform, keys in EXPECTED.items():
        available = set(entity.get(platform, {}))
        missing = keys - available
        assert not missing, f"{path.name}: missing {platform} names for {sorted(missing)}"
        for key in keys:
            assert entity[platform][key].get("name"), f"{path.name}: empty name for {platform}.{key}"


@pytest.mark.parametrize("path", TRANSLATION_FILES, ids=lambda p: p.name)
def test_no_orphan_translation_keys(path: Path):
    entity = json.loads(path.read_text(encoding="utf-8"))["entity"]
    for platform, translated in entity.items():
        orphans = set(translated) - EXPECTED.get(platform, set())
        assert not orphans, f"{path.name}: translations for unknown {platform} keys {sorted(orphans)}"


# {(platform, translation_key): option keys} for entities with translated states
EXPECTED_STATES: dict[tuple[str, str], set[str]] = (
    {("select", m["key"]): set(m["options"].values()) for m in KNOWN_SELECT_PROPS.values()}
    | {
        # The FoamWash shares most names with the T16, with some other options.
        ("select", FOAMWASH_NAMES[k]): set(T16_STEAM_SELECT_OPTIONS.get(k, {}).values())
        | set(H15_FOAMWASH_SELECT_OPTIONS.get(k, {}).values())
        | ({"custom_weekdays"} if k == (1, 77) else set())
        for k in {**T16_STEAM_SELECT_OPTIONS, **H15_FOAMWASH_SELECT_OPTIONS}
    }
    | {
        ("sensor", m["key"]): set(m["options"].values())
        for m in KNOWN_MQTT_PROPS.values()
        if "options" in m
    }
    | {
        ("sensor", "h15_mix_status"): set(H15_MIX_STATUS.values()),
        ("sensor", "t16_work_state"): set(T16_WORK_STATE_OPTIONS),
        ("sensor", "t16_dirty_tank_status"): set(T16_DIRTY_TANK_STATUS_OPTIONS),
    }
)


@pytest.mark.parametrize("path", TRANSLATION_FILES, ids=lambda p: p.name)
def test_all_option_states_translated(path: Path):
    entity = json.loads(path.read_text(encoding="utf-8"))["entity"]
    for (platform, key), options in EXPECTED_STATES.items():
        states = entity[platform][key].get("state", {})
        assert set(states) == options, f"{path.name}: {platform}.{key} states {sorted(states)} != {sorted(options)}"
        for option in options:
            assert states[option], f"{path.name}: empty state label for {platform}.{key}.{option}"


def test_models_only_use_translated_options():
    """The T16 family and the FoamWash share the select names and states."""
    for tables in PRO_HEAT_TABLES.values():
        for key, options in tables.select_options.items():
            translated = EXPECTED_STATES[("select", tables.translation_keys[key])]
            assert set(options.values()) <= translated, (tables.name, key)


def test_option_keys_are_valid_translation_keys():
    # hassfest only accepts lowercase snake_case state keys
    for (_, key), options in EXPECTED_STATES.items():
        for option in options:
            assert option.isascii() and option == option.lower() and " " not in option, f"{key}: {option!r}"


def test_partial_translations_have_valid_keys_and_placeholders():
    """Partial locale files (e.g. he.json) must still be valid JSON with known keys."""
    english = _leaf_strings(
        json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))
    )
    checked = set(TRANSLATION_FILES)
    partial_files = sorted(
        path for path in (COMPONENT / "translations").glob("*.json") if path not in checked
    )
    assert partial_files, "Expected at least one partial translation file (he.json)"
    for path in partial_files:
        translated = _leaf_strings(json.loads(path.read_text(encoding="utf-8")))
        assert translated, f"{path.name}: empty translation file"
        unknown = set(translated) - set(english)
        assert not unknown, f"{path.name}: unknown keys {sorted(unknown)}"
        for key, value in translated.items():
            assert isinstance(value, str) and value.strip(), f"{path.name}: empty value for {key}"
            assert _placeholders(value) == _placeholders(english[key]), f"{path.name}: placeholders mismatch for {key}"


@pytest.mark.parametrize(
    "path", [COMPONENT / "strings.json", *sorted((COMPONENT / "translations").glob("*.json"))],
    ids=lambda p: p.name,
)
def test_profile_warning_lists_no_model(path: Path):
    """The warning is about every profile: a list of models gets out of date."""
    text = json.loads(path.read_text(encoding="utf-8"))["options"]["step"]["init"]["description"]
    assert not [name for name in ("H14", "H15", "T16") if name in text]
