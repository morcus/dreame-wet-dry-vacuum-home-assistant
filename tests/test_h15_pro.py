"""Settings, commands and entities of the H15 Pro (w2448e, issue #20)."""
import asyncio
import json
import types
from pathlib import Path

import pytest
from test_h15_foamwash import _entities
from test_h15_foamwash_controls import _coordinator
from test_t16 import _run_t16_setup

from custom_components.dreame_wet_dry_vacuum.const import (
    H15_BUTTON_COMMANDS,
    PRO_HEAT_TABLES,
    build_h15_command_plan,
    build_h15_write_plan,
)

PRO = "h15_pro"
MODEL = "dreame.hold.w2448e"
PROPS = {
    (1, 7): 0, (1, 8): 4, (1, 9): 0, (1, 10): 1, (1, 14): 60, (1, 17): 4,
    (1, 28): 4, (1, 75): 4, (1, 76): 0, (1, 77): 0, (1, 81): 4, (1, 82): 1,
    (1, 83): 1, (2, 1): 4, (3, 1): 86, (4, 1): 0, (4, 2): 0, (4, 6): 0,
    (6, 7): 3000, (7, 7): 3000, (16, 1): 2, (16, 2): 3, (16, 6): 1, (16, 7): 4,
    (19, 3): 3000, (24, 1): 15,
}
# What the app does not show for this model, or the vacuum refused (23.1).
EXCLUDED = {
    (1, 3): 1, (1, 4): 0, (1, 11): 0, (1, 67): 5, (1, 84): 0, (16, 8): 0,
    (23, 1): 1, (25, 1): 2, (26, 1): 0, (26, 2): 0, (26, 3): 3,
}
PLATFORMS = ("sensor", "binary_sensor", "switch", "select", "number", "time", "button", "update")


def _make(component, props=PROPS):
    coord = _coordinator(component, props, model=MODEL)
    for (siid, piid), value in props.items():
        coord.props[(siid, piid)] = value
    coord.data = coord._build_data()
    return coord


@pytest.fixture
def pro(component):
    coord = _make(component)
    yield coord
    _close(coord)


def _close(coord):
    for coro in coord.background.values():
        coro.close()


def _all(component, coord, platforms=PLATFORMS):
    return {
        (platform, entity._attr_unique_id.removeprefix("foam_")): entity
        for platform in platforms
        for entity in _entities(component, coord, platform)
    }


def _sent(coord):
    return coord.api.set_h15_properties.await_args.args[1]


def test_the_model_is_experimental_and_writable(component, pro):
    assert pro.profile == component["models"].H15_PRO
    assert pro.profile.writable and not pro.profile.tested
    assert pro.is_pro_heat
    assert not (pro.is_h15_pro_heat or pro.is_t16 or pro.is_h15_foamwash)
    assert set(PLATFORMS) == {p for p in PLATFORMS if p in pro.profile.platforms}


CONTROLS = {
    *(("select", f"h15_setting_{k}") for k in (
        "16_7", "16_1", "16_2", "1_8", "1_10", "1_77", "1_17")),
    *(("switch", f"h15_setting_{k}") for k in (
        "16_6", "1_7", "1_9",
        "24_1_bit_0", "24_1_bit_1", "24_1_bit_2", "24_1_bit_4",
        *(f"1_77_day_{day}" for day in range(7)))),
    ("number", "h15_setting_1_14"),
    ("time", "h15_setting_1_76"),
    *(("button", f"h15_command_{c}") for c in (
        "start_self_clean", "resume_self_clean", "stop_self_clean",
        "start_self_dry", "stop_self_dry", "reset_front_brush", "reset_filter")),
}
CONTROL_PLATFORMS = ("switch", "select", "number", "time", "button")


def test_controls_and_unique_ids(component, pro):
    assert set(_all(component, pro, CONTROL_PLATFORMS)) == CONTROLS


def test_excluded_settings_never_get_a_control(component):
    coord = _make(component, {**PROPS, **EXCLUDED})
    assert set(_all(component, coord, CONTROL_PLATFORMS)) == CONTROLS
    _close(coord)


@pytest.mark.parametrize("key", EXCLUDED)
def test_excluded_settings_cannot_be_written(key):
    with pytest.raises(ValueError, match="not a writable setting"):
        build_h15_write_plan(key, EXCLUDED[key], {**PROPS, **EXCLUDED}, profile_key=PRO)


def test_every_entity_is_named_by_an_existing_translation(component, pro):
    names = json.loads(
        (Path(component["coordinator"].__file__).parent / "strings.json").read_text(encoding="utf-8")
    )["entity"]
    for (platform, unique_id), entity in _all(component, pro).items():
        assert entity._attr_translation_key in names[platform], unique_id
        assert not getattr(entity, "_attr_name", None), unique_id


def test_sensors(component, pro):
    found = _all(component, pro)
    assert found[("sensor", "h15_property_1_28")].native_value == "charging"
    assert ("sensor", "h15_property_6_7") in found
    # A single roller brush, even with a value in 7.7.
    assert not [uid for _, uid in found if "back_brush" in uid or uid == "h15_property_7_7"]


def test_dirty_tank_full_alert(component, pro):
    pro._apply_mqtt_state({(4, 2): 4096, (4, 6): 81})
    found = _all(component, pro)
    alert = found[("binary_sensor", "h15_error_12_1")]
    assert alert.is_on is True
    # 4.6 can stay on "full" after the tank was emptied: not used, no sensor.
    pro._apply_mqtt_state({(4, 2): 0})
    assert alert.is_on is False
    assert ("sensor", "h15_property_4_6") not in found
    assert alert._attr_translation_key == "dirty_tank_full"


@pytest.mark.parametrize(("key", "value", "plan"), [
    ((16, 7), 1, {(16, 7): 1, (16, 1): 1, (16, 2): 2, (16, 6): 1}),
    ((16, 7), 4, {(16, 7): 4, (16, 1): 2, (16, 2): 2, (16, 6): 1}),
    ((16, 1), 3, {(16, 1): 3, (16, 2): 3, (16, 7): 4, (16, 6): 1}),
    ((16, 2), 2, {(16, 1): 2, (16, 2): 2, (16, 7): 4, (16, 6): 1}),
    ((16, 6), 0, {(16, 6): 0}),
    ((1, 7), 1, {(1, 7): 1}),
    ((1, 9), 0, {(1, 9): 0}),
    ((1, 8), 3, {(1, 8): 3, (1, 81): 3, (1, 75): 3, (1, 10): 1, (1, 82): 1, (1, 83): 1}),
    ((1, 10), 3, {(1, 8): 4, (1, 81): 4, (1, 75): 4, (1, 10): 3, (1, 82): 3, (1, 83): 3}),
    ((1, 14), 30, {(1, 14): 30}),
    ((1, 77), 11111, {(1, 77): 11111, (1, 76): 0}),
])
def test_write_plans(key, value, plan):
    assert build_h15_write_plan(key, value, PROPS, profile_key=PRO) == plan


@pytest.mark.parametrize(("key", "value"), [
    # No turbo or hot water cleaning, no third water level, no steam.
    ((16, 7), 3), ((16, 7), 2), ((16, 2), 1), ((16, 1), 4), ((1, 8), 5), ((1, 8), 6),
    ((1, 10), 2), ((1, 17), 26),
])
def test_what_the_app_does_not_offer_is_refused(key, value):
    with pytest.raises(ValueError, match="Unsupported"):
        build_h15_write_plan(key, value, PROPS, profile_key=PRO)


@pytest.mark.parametrize(("key", "value", "missing"), [
    ((16, 1), 3, (16, 2)), ((16, 2), 2, (16, 1)), ((1, 8), 3, (1, 10)), ((1, 10), 3, (1, 8)),
])
def test_an_unknown_companion_is_never_guessed(key, value, missing):
    props = {k: v for k, v in PROPS.items() if k != missing}
    with pytest.raises(ValueError):
        build_h15_write_plan(key, value, props, profile_key=PRO)


@pytest.mark.parametrize(("bit", "written"), [(0, 14), (1, 13), (2, 11)])
def test_lifting_arm(bit, written):
    assert build_h15_write_plan((24, 1), 1, PROPS, arm_bit=bit, profile_key=PRO) == {(24, 1): written}


def test_lifting_arm_has_no_hot_water_mode():
    with pytest.raises(ValueError, match="lifting arm"):
        build_h15_write_plan((24, 1), 1, PROPS, arm_bit=3, profile_key=PRO)


def test_controls_send_the_app_values(component, pro):
    found = _all(component, pro)
    assert found[("switch", "h15_setting_1_7")].is_on is True
    asyncio.run(found[("switch", "h15_setting_1_7")].async_turn_off())
    assert _sent(pro) == {(1, 7): 1}
    asyncio.run(found[("select", "h15_setting_16_1")].async_select_option("strong"))
    assert _sent(pro) == {(16, 1): 3, (16, 2): 3, (16, 7): 4, (16, 6): 1}
    asyncio.run(found[("select", "h15_setting_1_8")].async_select_option("deep"))
    assert _sent(pro)[(1, 8)] == 3
    # Hot water and moisture protection do not exist here: never read before a write.
    asked = {
        (row["siid"], row["piid"])
        for call in pro.api.get_properties.await_args_list for row in call.args[1]
    }
    assert not asked & {(16, 8), (26, 2)}


def test_moisture_protection_is_not_assumed(pro):
    assert (26, 2) not in pro.props
    assert not pro.h15_app_defaults


@pytest.mark.parametrize(("command", "changes", "plan"), [
    ("start_self_clean", {}, {(1, 1): 4}),
    ("start_self_clean", {(1, 8): 3, (1, 28): 15}, {(1, 1): 3}),
    ("start_self_dry", {}, {(1, 2): 1}),
    ("start_self_dry", {(1, 10): 3}, {(1, 2): 4}),
    ("resume_self_clean", {(1, 28): 37}, {(1, 1): 1}),
    ("stop_self_clean", {(1, 28): 28}, {(1, 1): 0}),
    ("stop_self_dry", {(1, 28): 23}, {(1, 2): 0}),
    ("reset_front_brush", {}, {(6, 1): 1}),
    ("reset_filter", {}, {(19, 1): 1}),
])
def test_command_plans(command, changes, plan):
    assert build_h15_command_plan(command, {**PROPS, **changes}, profile_key=PRO) == plan


@pytest.mark.parametrize(("command", "changes"), [
    ("start_self_clean", {(3, 1): 19}),
    ("start_self_clean", {(1, 28): 16}),
    ("start_self_clean", {(4, 2): 4096}),
    ("start_self_dry", {(1, 28): 3}),
])
def test_refused_commands(command, changes):
    with pytest.raises(ValueError):
        build_h15_command_plan(command, {**PROPS, **changes}, profile_key=PRO)


@pytest.mark.parametrize("command", ["move_forward", "move_backward", "reset_back_brush"])
def test_commands_the_model_does_not_have(pro, command):
    props = {**PROPS, (10, 1): 2}
    pro.props[(10, 1)] = 2
    with pytest.raises(ValueError, match="not supported on H15 Pro"):
        build_h15_command_plan(command, props, profile_key=PRO)
    with pytest.raises(ValueError, match="Unsupported command"):
        asyncio.run(pro.async_send_h15_command(command))
    pro.api.set_h15_properties.assert_not_awaited()
    # The H15 Pro Heat keeps them.
    assert build_h15_command_plan(command, props)


def test_other_models_keep_all_their_commands():
    for key, tables in PRO_HEAT_TABLES.items():
        assert (tables.commands is None) is (key != PRO)
    assert {"move_forward", "move_backward", "reset_back_brush"} < set(H15_BUTTON_COMMANDS)


def _entry(entity_id, unique_id):
    return types.SimpleNamespace(
        entity_id=entity_id, domain=entity_id.split(".")[0], unique_id=unique_id, disabled_by=None
    )


def _old_entries():
    return [
        _entry("sensor.status", "dev1_2.1"),
        _entry("sensor.battery", "dev1_3.1"),
        _entry("binary_sensor.online", "dev1_online"),
        _entry("binary_sensor.charging", "dev1_charging"),
        # Left by the H14 Pro profile of the first versions.
        _entry("switch.light", "dev1_light_control"),
        _entry("select.suction", "dev1_h15_setting_16_1"),
    ]


def _setup(component, monkeypatch, entries, name, model=MODEL, **data):
    return _run_t16_setup(
        component, monkeypatch, model=model, display_name="Dreame", entries=entries,
        entry_data={"_profile_schema": 1, **data}, module_name=name,
    )


def test_upgrade_from_generic_cleans_up_once(component, monkeypatch, caplog):
    entries = _old_entries()
    module, hass, entry, created, _, removed = _setup(component, monkeypatch, entries, "h15_pro_up")
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert created[0].profile.key == PRO
    assert "loaded read-only" not in caplog.text
    assert set(removed) == {"sensor.status", "sensor.battery", "switch.light"}
    assert entry.data["_h15_pro_entity_schema"] == 1
    assert "_t16_entity_schema" not in entry.data

    entries.append(_entry("sensor.kept", "dev1_2.1"))
    entries.append(_entry("switch.kept", "dev1_light_control"))
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


@pytest.mark.parametrize("model", [
    "dreame.hold.w2306e", "dreame.hold.w2449e", "dreame.hold.w2506",
    "dreame.hold.w2515e", "dreame.hold.w2625l", "dreame.hold.unknown",
])
def test_the_cleanup_leaves_other_models_alone(component, monkeypatch, model):
    entries = [_entry("binary_sensor.online", "dev1_online")]
    module, hass, entry, *_, removed = _setup(
        component, monkeypatch, entries, "h15_pro_other", model=model, _h15_entity_schema=2
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_h15_pro_entity_schema" not in entry.data
