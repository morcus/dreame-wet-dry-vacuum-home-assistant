"""Tests for the T16 Pro Steam profile (dreame.hold.w2619e, issue #17)."""
import asyncio
import types
from unittest.mock import AsyncMock

import pytest
from test_t16 import _make_t16_coordinator, _run_t16_setup

from custom_components.dreame_wet_dry_vacuum.const import (
    PRO_HEAT_TABLES,
    T16_LIVE_CONTROL_KEYS,
    T16_PRIMARY_SELECT_KEYS,
    build_h15_command_plan,
    build_h15_write_plan,
)
from custom_components.dreame_wet_dry_vacuum.diagnostics import build_diagnostics

STEAM = "t16_pro_steam"
MODEL = "dreame.hold.w2619e"

# Settings and states from the first diagnostics of issue #17, with
# self-cleaning set to Steam (Dampf) and cleaning to Turbo (Turbomodus).
STEAM_PROPS = {
    (1, 3): 1, (1, 4): 0, (1, 7): 0, (1, 8): 6, (1, 9): 0, (1, 10): 1,
    (1, 14): 60, (1, 17): 3, (1, 28): 15, (1, 53): 10, (1, 54): 2,
    (1, 67): 2, (1, 75): 6, (1, 76): 0, (1, 77): 0, (1, 81): 6, (1, 82): 1,
    (1, 83): 1, (2, 1): 15, (3, 1): 100, (4, 1): 0, (4, 2): 0, (4, 6): 0,
    (6, 6): 3600, (6, 7): 3577, (16, 1): 2, (16, 2): 3, (16, 6): 1,
    (16, 7): 3, (16, 8): 2, (19, 2): 3600, (19, 3): 3582, (23, 1): 0,
    (24, 1): 0, (26, 1): 1,
}


def _make_steam_coordinator(component):
    coordinator = _make_t16_coordinator(
        component, model=MODEL, display_name="Dreame T16 Pro Steam"
    )
    coordinator.props.clear()
    coordinator.props.update(STEAM_PROPS)
    coordinator.data = coordinator._build_data()
    coordinator._start_background = lambda coro, name: coro.close()
    return coordinator


def _collecting_steam_coordinator(component):
    """Keep the read-backs, to run them without a real loop."""
    coordinator = _make_steam_coordinator(component)
    coordinator.background = []
    coordinator._start_background = lambda coro, name: coordinator.background.append(coro)
    return coordinator


def _setup(component, platform, coordinator):
    entities = []
    entry = types.SimpleNamespace(runtime_data=coordinator)
    asyncio.run(component[platform].async_setup_entry(None, entry, entities.extend))
    return entities


def _written(coordinator):
    return coordinator.api.set_h15_properties.call_args.args[1]


def test_steam_model_gets_its_own_profile(component):
    models = component["models"]
    for model in (MODEL, MODEL.upper()):
        assert models.get_profile(model) == models.T16_PRO_STEAM
    assert models.T16_PRO_STEAM.is_t16 is True
    assert models.T16_PRO_STEAM.platforms == models.T16_PRO_HEAT.platforms
    # Close variants stay read-only until somebody checks them.
    assert models.get_profile("dreame.hold.w2619g") == models.GENERIC
    # A forced profile still wins (the reporter ran t16_pro_heat before).
    assert models.get_profile(MODEL, "t16_pro_heat") == models.T16_PRO_HEAT


def test_steam_entities_are_the_t16_ones_plus_the_extra_controls(component):
    steam = _make_steam_coordinator(component)
    heat = _make_t16_coordinator(component)

    selects = {s._key: s for s in _setup(component, "select", steam)}
    assert set(selects) == T16_PRIMARY_SELECT_KEYS | {(1, 8), (23, 1), (27, 2)}
    switches = _setup(component, "switch", steam)
    keys = {s._key for s in switches if hasattr(s, "_key")}
    assert keys == {(1, 7), (1, 9), (1, 4), (16, 6), (1, 3), (1, 77), (1, 87), (27, 1)}
    assert all("_attr_name" not in e.__dict__ for e in (*selects.values(), *switches))

    # Same IDs and platforms as the T16 Pro Heat for everything they share.
    def ids(coordinator, platform):
        return {e._attr_unique_id for e in _setup(component, platform, coordinator)}

    prefix = "t16-device_h15_setting_"
    assert ids(steam, "select") - ids(heat, "select") == {
        prefix + "1_8",
        prefix + "23_1",
        prefix + "27_2",
    }
    assert ids(steam, "switch") - ids(heat, "switch") == {
        prefix + "1_3", prefix + "1_87", prefix + "27_1",
    }
    assert ids(steam, "number") - ids(heat, "number") == {prefix + "27_3"}
    for platform in ("button", "binary_sensor", "update"):
        assert ids(steam, platform) == ids(heat, platform)


def test_steam_shows_the_values_reported_in_issue_17(component):
    coord = _make_steam_coordinator(component)
    selects = {s._key: s for s in _setup(component, "select", coord)}
    assert {key: s.current_option for key, s in selects.items()} == {
        (1, 8): "steam",
        (16, 7): "turbo",
        (23, 1): "balanced",
        (16, 1): "standard",
        (16, 2): "high",
        (1, 10): "high_speed",
        (1, 67): "intelligent",
        (1, 77): "off",
        (1, 17): "german",
        (27, 2): None,
    }
    assert selects[(1, 8)].options == ["smart", "steam"]
    assert selects[(16, 7)].options == ["eco", "turbo", "wood_floor", "personalized"]
    assert selects[(23, 1)].options == ["light", "balanced", "strong"]
    labels = component["sensor"].DreameH15PropertySensor
    assert labels(coord, (16, 7)).native_value == "Turbo Mode"
    assert labels(coord, (1, 8)).native_value == "Steam"

    # Second diagnostics: Smart and Holzpflege-Modus.
    coord.props.update({(1, 8): 4, (16, 7): 8})
    coord.data = coord._build_data()
    assert selects[(1, 8)].current_option == "smart"
    assert selects[(16, 7)].current_option == "wood_floor"

    light = component["switch"].DreameH15Switch(coord, (1, 3))
    assert light.is_on is True
    assert light._attr_translation_key == "light_control"


@pytest.mark.parametrize(
    ("option", "raw"), [("eco", 1), ("turbo", 3), ("wood_floor", 8), ("personalized", 4)]
)
def test_steam_cleaning_mode_leaves_suction_and_water_alone(component, option, raw):
    coord = _make_steam_coordinator(component)
    mode = component["select"].DreameH15Select(coord, (16, 7))
    asyncio.run(mode.async_select_option(option))
    assert _written(coord) == {(16, 7): raw, (16, 6): 1}


def test_steam_light_and_traction_writes(component):
    coord = _make_steam_coordinator(component)
    light = component["switch"].DreameH15Switch(coord, (1, 3))
    asyncio.run(light.async_turn_off())
    assert _written(coord) == {(1, 3): 0}
    asyncio.run(light.async_turn_on())
    assert _written(coord) == {(1, 3): 1}
    traction = component["select"].DreameH15Select(coord, (23, 1))
    for option, raw in (("light", 1), ("balanced", 0), ("strong", 2)):
        asyncio.run(traction.async_select_option(option))
        assert _written(coord) == {(23, 1): raw}


@pytest.mark.parametrize(("option", "raw"), [("smart", 4), ("steam", 6)])
def test_steam_self_clean_mode_is_written_like_the_app(component, option, raw):
    coord = _make_steam_coordinator(component)
    mode = component["select"].DreameH15Select(coord, (1, 8))
    asyncio.run(mode.async_select_option(option))
    # The app sends the three mode / drying pairs together for this model.
    assert _written(coord) == {
        (1, 8): raw, (1, 81): raw, (1, 75): raw,
        (1, 10): 1, (1, 82): 1, (1, 83): 1,
    }


def test_drying_mode_can_change_while_steam_is_selected():
    plan = build_h15_write_plan((1, 10), 3, STEAM_PROPS, profile_key=STEAM)
    assert plan == {
        (1, 8): 6, (1, 81): 6, (1, 75): 6,
        (1, 10): 3, (1, 82): 3, (1, 83): 3,
    }
    # The T16 Pro Heat has no steam mode: it still refuses the unknown value.
    with pytest.raises(ValueError, match="companion"):
        build_h15_write_plan((1, 10), 3, STEAM_PROPS, profile_key="t16_pro_heat")


@pytest.mark.parametrize(
    ("profile", "mode", "command"),
    [
        (STEAM, 6, 6),
        (STEAM, 4, 4),
        # Unknown mode: Smart, the app default.
        (STEAM, None, 4),
        (STEAM, 99, 4),
        # Never start a steam cycle on a model without steam.
        ("t16_pro_heat", 6, 4),
        ("h15_pro_heat", 6, 4),
    ],
)
def test_start_self_clean_uses_the_selected_mode(profile, mode, command):
    props = {**STEAM_PROPS, (1, 8): mode}
    plan = build_h15_command_plan("start_self_clean", props, profile_key=profile)
    assert plan == {(1, 1): command}


@pytest.mark.parametrize("profile", ["t16_pro_heat", "h15_pro_heat"])
@pytest.mark.parametrize(
    "setting",
    [((1, 8), 6), ((1, 3), 0), ((1, 87), 1), ((27, 1), 0), ((27, 2), 1), ((27, 3), 50)],
)
def test_steam_settings_are_refused_on_other_models(profile, setting):
    key, value = setting
    with pytest.raises(ValueError):
        build_h15_write_plan(key, value, STEAM_PROPS, profile_key=profile)


def test_steam_reads_and_keeps_its_extra_settings(component):
    tables = PRO_HEAT_TABLES[STEAM]
    extra = {(1, 3), (1, 87), (23, 1), (27, 1), (27, 2), (27, 3)}
    assert set(tables.live_control_keys) == set(T16_LIVE_CONTROL_KEYS) | extra
    assert len(tables.live_control_keys) == len(set(tables.live_control_keys))
    coord = _make_steam_coordinator(component)
    heat = _make_t16_coordinator(component)
    for key in (*extra, (1, 8)):
        assert coord._h15_is_persisted(key) is True
        assert heat._h15_is_persisted(key) is False


def test_steam_diagnostics(component):
    diag = build_diagnostics(_make_steam_coordinator(component), {})
    assert diag["profile"]["key"] == STEAM
    assert diag["h15_pro_heat_profile"] is False
    assert "t16" in diag and "h15" not in diag


def test_steam_upgrade_from_generic_cleans_up_once(component, monkeypatch, caplog):
    def entity(entity_id, unique_id):
        return types.SimpleNamespace(
            entity_id=entity_id,
            domain=entity_id.split(".")[0],
            unique_id=unique_id,
            disabled_by=None,
        )

    entries = [
        entity("sensor.status", "dev1_2.1"),
        entity("sensor.battery", "dev1_3.1"),
        entity("binary_sensor.online", "dev1_online"),
        entity("binary_sensor.charging", "dev1_charging"),
        entity("select.suction", "dev1_h15_setting_16_1"),
    ]
    module, hass, entry, created, _, removed = _run_t16_setup(
        component,
        monkeypatch,
        model=MODEL,
        display_name="Dreame T16 Pro Steam",
        entries=entries,
        entry_data={"_profile_schema": 1},
        module_name="t16_steam_from_generic",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert created[0].profile == component["models"].T16_PRO_STEAM
    assert "loaded read-only" not in caplog.text
    assert set(removed) == {"sensor.status", "sensor.battery"}
    assert entry.data["_t16_entity_schema"] == 1

    entries.append(entity("sensor.kept", "dev1_2.1"))
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


def test_steam_never_writes_values_the_vacuum_did_not_report():
    assert build_h15_write_plan((16, 2), 3, {}, profile_key=STEAM) == {
        (16, 2): 3, (16, 7): 4, (16, 6): 1,
    }
    assert build_h15_write_plan((16, 1), 3, {}, profile_key=STEAM) == {
        (16, 1): 3, (16, 7): 4, (16, 6): 1,
    }
    assert build_h15_write_plan((1, 10), 3, {}, profile_key=STEAM) == {
        (1, 10): 3, (1, 82): 3, (1, 83): 3,
    }


LIGHT = (1, 3)


def _read_back(component, monkeypatch, coord, rows):
    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", no_sleep)
    coord.api.get_properties = AsyncMock(return_value=rows)
    asyncio.run(coord.background.pop(0))


def _close(coord):
    for coro in coord.background:
        coro.close()


def test_steam_reads_a_setting_back_after_writing_it(component, monkeypatch):
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    assert coord.props[LIGHT] == 0
    # The vacuum did not apply it: show its real state.
    _read_back(component, monkeypatch, coord, [{"siid": 1, "piid": 3, "code": 0, "value": 1}])
    assert coord.api.get_properties.await_args.args[1] == [{"siid": 1, "piid": 3}]
    assert coord.props[LIGHT] == 1
    assert coord.data["1.3"] == 1


@pytest.mark.parametrize("newer", ["write", "mqtt"])
def test_read_back_never_replaces_a_newer_value(component, monkeypatch, newer):
    coord = _collecting_steam_coordinator(component)
    coord._schedule_h15_awake_refresh = lambda: None
    asyncio.run(coord.async_set_h15_setting((23, 1), 2))
    if newer == "write":
        asyncio.run(coord.async_set_h15_setting((23, 1), 1))
    else:
        coord._apply_mqtt_state({(23, 1): 1})
    _read_back(component, monkeypatch, coord, [{"siid": 23, "piid": 1, "code": 0, "value": 2}])
    assert coord.props[(23, 1)] == 1
    _close(coord)


@pytest.mark.parametrize("rows", [[], None, [{"siid": 1, "piid": 3, "code": -704042011}]])
def test_read_back_without_an_answer_keeps_the_written_value(component, monkeypatch, rows):
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    _read_back(component, monkeypatch, coord, rows)
    assert coord.props[LIGHT] == 0


def test_read_back_failure_is_not_fatal(component, monkeypatch):
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    coord.api.get_properties = AsyncMock(side_effect=RuntimeError("secret text"))

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", no_sleep)
    asyncio.run(coord.background.pop())
    assert coord.props[LIGHT] == 0
    write = build_diagnostics(coord, {})["write_history"][0]
    assert write["read_back_error"] == "RuntimeError"
    assert "secret" not in str(write)


def test_only_some_models_read_back(component):
    for key, tables in PRO_HEAT_TABLES.items():
        assert tables.read_back is (key in {STEAM, "h15_foamwash", "h15_pro"})
    heat = _make_t16_coordinator(component)
    heat._start_background = None  # Would fail if called.
    asyncio.run(heat.async_set_h15_setting((1, 7), 1))
    assert len(heat.write_history) == 1


def test_diagnostics_show_each_write_and_its_answers(component, monkeypatch):
    coord = _collecting_steam_coordinator(component)
    answer = {"code": 0, "data_code": 0, "rows": [{"siid": 1, "piid": 3, "code": 0}]}

    async def write(_did, _plan):
        coord.api.last_set_answer = answer
        return True

    coord.api.set_h15_properties = write
    asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    _read_back(component, monkeypatch, coord, [{"siid": 1, "piid": 3, "code": 0, "value": 1}])

    async def refuse(_did, _plan):
        return False

    coord.api.set_h15_properties = refuse
    with pytest.raises(component["error"]):
        asyncio.run(coord.async_set_h15_setting((23, 1), 2))

    first, second = build_diagnostics(coord, {})["write_history"]
    assert first["props"] == {"1.3": 0}
    assert first["confirmed"] is True
    assert first["answer"] == answer
    assert first["read_back"] == {"1.3": 1}
    assert first["read_back_codes"] == {}
    # The answer of an earlier write is never shown for a later one.
    assert second["props"] == {"23.1": 2}
    assert second["confirmed"] is False
    assert second["answer"] is None
    assert "read_back" not in second


def test_write_history_is_bounded_and_notes_failures(component):
    coord = _collecting_steam_coordinator(component)
    coord.api.set_h15_properties = AsyncMock(side_effect=RuntimeError("secret text"))
    for _ in range(60):
        with pytest.raises(RuntimeError):
            asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    writes = build_diagnostics(coord, {})["write_history"]
    assert len(writes) == 50
    assert writes[-1]["answer"] == {"error": "RuntimeError"}
    assert coord.background == []


def _entity(component, platform, coord, key):
    return next(
        e for e in _setup(component, platform, coord) if getattr(e, "_key", None) == key
    )


def test_steam_balance_boost(component):
    coord = _make_steam_coordinator(component)
    switch = _entity(component, "switch", coord, (1, 87))
    assert switch.is_on is None
    asyncio.run(switch.async_turn_on())
    assert _written(coord) == {(1, 87): 1}
    assert switch.is_on is True
    asyncio.run(switch.async_turn_off())
    assert _written(coord) == {(1, 87): 0}
    assert switch.is_on is False


def test_steam_ambient_light_switch_is_inverted(component):
    coord = _make_steam_coordinator(component)
    switch = _entity(component, "switch", coord, (27, 1))
    asyncio.run(switch.async_turn_on())
    assert _written(coord) == {(27, 1): 0}
    assert switch.is_on is True
    asyncio.run(switch.async_turn_off())
    assert _written(coord) == {(27, 1): 1}
    assert switch.is_on is False


def test_steam_ambient_light_effect_and_brightness(component):
    coord = _make_steam_coordinator(component)
    coord.props[(27, 1)] = 0
    effect = _entity(component, "select", coord, (27, 2))
    for option, raw in (("vibrant", 0), ("elegant", 1), ("tranquil", 2)):
        asyncio.run(effect.async_select_option(option))
        assert _written(coord) == {(27, 2): raw}
        assert effect.current_option == option
    brightness = _entity(component, "number", coord, (27, 3))
    assert brightness._attr_native_min_value == 0
    assert brightness._attr_native_max_value == 100
    assert brightness._attr_native_step == 1
    assert brightness._attr_native_unit_of_measurement == "%"
    asyncio.run(brightness.async_set_native_value(35))
    assert _written(coord) == {(27, 3): 35}
    assert brightness.native_value == 35
    with pytest.raises(component["error"]):
        asyncio.run(brightness.async_set_native_value(101))

    # As in the app, both are refused while the light is off.
    coord.props[(27, 1)] = 1
    coord.api.set_h15_properties.reset_mock()
    with pytest.raises(component["error"], match="ambient light"):
        asyncio.run(brightness.async_set_native_value(50))
    with pytest.raises(component["error"], match="ambient light"):
        asyncio.run(effect.async_select_option("elegant"))
    coord.api.set_h15_properties.assert_not_called()


def test_steam_hides_a_setting_the_vacuum_does_not_have(component):
    coord = _make_steam_coordinator(component)
    coord.props.update({(27, 1): -1, (27, 2): -1, (27, 3): -1, (1, 87): -1})
    for platform in ("switch", "select", "number"):
        keys = {getattr(e, "_key", None) for e in _setup(component, platform, coord)}
        assert not keys & {(27, 1), (27, 2), (27, 3), (1, 87)}


@pytest.mark.parametrize("dry_mode", [1, 3, None])
def test_steam_starts_drying_like_the_app(dry_mode):
    props = {(1, 28): 4, (3, 1): 50, (1, 10): dry_mode}
    assert build_h15_command_plan("start_self_dry", props, profile_key=STEAM) == {(1, 2): 2}


def test_other_models_still_start_drying_with_their_mode():
    props = {(1, 28): 4, (3, 1): 50, (1, 10): 3}
    for profile in ("h15_pro_heat", "t16_pro_heat"):
        assert build_h15_command_plan("start_self_dry", props, profile_key=profile) == {(1, 2): 4}


@pytest.mark.parametrize(("mode", "battery", "allowed"), [(6, 24, False), (6, 25, True), (4, 20, True), (4, 19, False)])
def test_steam_self_cleaning_needs_more_battery(mode, battery, allowed):
    props = {(1, 28): 4, (3, 1): battery, (1, 8): mode}
    if allowed:
        assert build_h15_command_plan("start_self_clean", props, profile_key=STEAM) == {(1, 1): mode}
    else:
        with pytest.raises(ValueError, match="battery"):
            build_h15_command_plan("start_self_clean", props, profile_key=STEAM)


@pytest.mark.parametrize("profile", ["h15_pro_heat", "t16_pro_heat", STEAM])
def test_smart_rewash_can_be_stopped_like_in_the_app(profile):
    props = {(1, 28): 36, (3, 1): 50}
    assert build_h15_command_plan("stop_self_clean", props, profile_key=profile) == {(1, 1): 0}


def _no_sleep(component, monkeypatch):
    waited = []

    async def sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", sleep)
    return waited


def test_read_back_asks_again_until_the_vacuum_answers(component, monkeypatch):
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    waited = _no_sleep(component, monkeypatch)
    answer = [{"siid": 1, "piid": 3, "code": 0, "value": 1}]
    coord.api.get_properties = AsyncMock(side_effect=[[], answer])
    asyncio.run(coord.background.pop())
    assert coord.props[LIGHT] == 1
    assert waited == [4, 6]
    assert build_diagnostics(coord, {})["write_history"][0]["read_back"] == {"1.3": 1}


def test_read_back_gives_up_after_three_tries(component, monkeypatch):
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting(LIGHT, 0))
    waited = _no_sleep(component, monkeypatch)
    coord.api.get_properties = AsyncMock(return_value=[])
    asyncio.run(coord.background.pop())
    assert coord.api.get_properties.await_count == len(waited) == 3
    assert coord.props[LIGHT] == 0


def test_read_back_asks_again_only_for_what_is_missing(component, monkeypatch):
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting((1, 10), 3))
    _no_sleep(component, monkeypatch)
    first = [
        {"siid": 1, "piid": 10, "code": 0, "value": 3},
        {"siid": 1, "piid": 82, "code": -1},
    ]
    coord.api.get_properties = AsyncMock(side_effect=[first, [], []])
    asyncio.run(coord.background.pop())
    again = {(row["siid"], row["piid"]) for row in coord.api.get_properties.await_args.args[1]}
    assert again == {(1, 8), (1, 75), (1, 81), (1, 83)}


def test_read_back_does_not_ask_for_a_setting_written_again(component, monkeypatch):
    """Else the answer about the second write is noted as the first one's."""
    coord = _collecting_steam_coordinator(component)
    asyncio.run(coord.async_set_h15_setting((23, 1), 2))
    asyncio.run(coord.async_set_h15_setting((23, 1), 1))
    _no_sleep(component, monkeypatch)
    coord.api.get_properties = AsyncMock(return_value=[])
    asyncio.run(coord.background.pop(0))
    coord.api.get_properties.assert_not_awaited()
    assert build_diagnostics(coord, {})["write_history"][0]["read_back"] == {}
    _close(coord)


def test_unpushed_settings_are_read_first_and_shown_at_once(component, monkeypatch):
    coord = _make_steam_coordinator(component)
    _no_sleep(component, monkeypatch)
    asked, shown = [], []

    async def read_properties(_did, keys, *, chunk_size, attempts):
        shown.append(coord.data["23.1"])
        asked.append(keys)
        assert (len(keys) <= chunk_size, attempts) == (True, 3)
        return {(23, 1): 2} if (23, 1) in keys else {}

    coord.api.read_properties = read_properties
    asyncio.run(coord._async_t16_awake_refresh())
    assert set(asked[0]) == {
        (1, 3), (1, 8), (1, 9), (1, 87), (23, 1), (27, 1), (27, 2), (27, 3),
    }
    assert [key for keys in asked for key in keys] == list(
        coord.profile.settings.live_control_keys
    )
    # Already there when the second group is asked.
    assert shown[:2] == [0, 2]


def test_live_read_keeps_a_value_pushed_meanwhile(component, monkeypatch):
    coord = _make_steam_coordinator(component)
    coord._schedule_h15_awake_refresh = lambda: None
    _no_sleep(component, monkeypatch)

    async def read_properties(_did, keys, **_kwargs):
        if (23, 1) not in keys:
            return {}
        coord._apply_mqtt_state({(23, 1): 1})
        return {(23, 1): 2}

    coord.api.read_properties = read_properties
    asyncio.run(coord._async_t16_awake_refresh())
    assert coord.props[(23, 1)] == 1


@pytest.mark.parametrize("error", [RuntimeError, OSError])
def test_live_read_failure_is_not_fatal(component, monkeypatch, error):
    coord = _make_steam_coordinator(component)
    _no_sleep(component, monkeypatch)
    coord.api.read_properties = AsyncMock(side_effect=error("x"))
    asyncio.run(coord._async_t16_awake_refresh())
    coord.api.read_properties.assert_awaited_once()


def test_dock_and_drying_switches_are_named_as_in_the_app(component):
    for coord in (_make_steam_coordinator(component), _make_t16_coordinator(component)):
        names = {
            s._key: s._attr_translation_key
            for s in _setup(component, "switch", coord)
            if getattr(s, "_key", None) in {(1, 7), (1, 9)}
        }
        assert names == {(1, 7): "t16_auto_self_clean", (1, 9): "t16_auto_brush_drying"}
    # Same names as before on the other models.
    for key in ("h15_pro", "h15_foamwash"):
        names = PRO_HEAT_TABLES[key].translation_keys
        assert names[(1, 7)] == "auto_backwash"
