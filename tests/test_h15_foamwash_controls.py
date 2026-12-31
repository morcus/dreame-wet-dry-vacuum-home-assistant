"""Settings and commands of the H15 Pro FoamWash (w2515e, issue #19)."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_h15_foamwash import _entities, _refresh

from custom_components.dreame_wet_dry_vacuum.const import (
    H15_BUTTON_COMMANDS,
    PRO_HEAT_TABLES,
    build_foamwash_command_plan,
    build_h15_command_plan,
    build_h15_write_plan,
    foamwash_command_settled,
)

FOAM = "h15_foamwash"
MODEL = "dreame.hold.w2515e"
# Values of the last scan in issue #19 (lifting arm: custom mode only).
PROPS = {
    (1, 7): 0, (1, 8): 3, (1, 9): 0, (1, 10): 1, (1, 14): 60, (1, 17): 4,
    (1, 67): 5, (1, 75): 3, (1, 76): 0, (1, 77): 0, (1, 81): 3, (1, 82): 1,
    (1, 83): 1, (1, 84): 0, (2, 1): 4, (3, 1): 86, (4, 1): 0, (4, 2): 0,
    (16, 1): 2, (16, 2): 3, (16, 6): 1, (16, 7): 4, (16, 8): 0, (24, 1): 15,
    (26, 1): 0, (26, 2): 1, (26, 3): 3,
}
PLATFORMS = ("switch", "select", "number", "time", "button")


def _coordinator(component, props=PROPS, model=MODEL, cache=None):
    """A FoamWash whose vacuum answers `props` and whose cloud cache holds `cache`."""
    device = dict(props)

    async def get_properties(_did, keys):
        pairs = [(row["siid"], row["piid"]) for row in keys]
        return [
            {"siid": s, "piid": p, "code": 0, "value": device[(s, p)]}
            if (s, p) in device else {"siid": s, "piid": p, "code": -1}
            for s, p in pairs
        ]

    async def read_properties(_did, keys):
        return {key: device[key] for key in keys if key in device}

    api = SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": True, "status": 4, "battery": 86}),
        get_status_props=AsyncMock(
            return_value={f"{s}.{p}": v for (s, p), v in (props if cache is None else cache).items()}
        ),
        get_properties=AsyncMock(side_effect=get_properties),
        read_properties=AsyncMock(side_effect=read_properties),
        set_h15_properties=AsyncMock(return_value=True),
        set_property=AsyncMock(return_value=True),
        last_set_answer=None,
    )
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "foam", {"model": model}
    )
    coord.device_values = device
    coord.background = {}

    def start(coro, name):
        if name in coord.background:
            coord.background[name].close()
        coord.background[name] = coro

    coord._start_background = start
    asyncio.run(_refresh(coord))
    return coord


@pytest.fixture
def foam(component):
    coord = _coordinator(component)
    yield coord
    for coro in coord.background.values():
        coro.close()


def _all(component, coord):
    return {
        (platform, entity._attr_unique_id): entity
        for platform in PLATFORMS
        for entity in _entities(component, coord, platform)
    }


def _entity(component, coord, platform, suffix):
    return _all(component, coord)[(platform, f"foam_h15_{suffix}")]


def _sent(coord):
    return coord.api.set_h15_properties.await_args.args[1]


def test_the_model_is_supported_and_writable(foam):
    assert foam.profile.writable and foam.profile.tested
    assert not foam.is_pro_heat and not foam.is_t16


def test_entities_and_unique_ids(component, foam):
    assert set(_all(component, foam)) == {
        *(("select", f"foam_h15_setting_{k}") for k in (
            "16_7", "16_1", "16_2", "1_8", "1_10", "1_67", "26_3", "1_77", "1_17")),
        *(("switch", f"foam_h15_setting_{k}") for k in (
            "16_6", "1_84", "1_7", "1_9", "26_1", "26_2",
            "24_1_bit_0", "24_1_bit_1", "24_1_bit_2", "24_1_bit_4",
            *(f"1_77_day_{day}" for day in range(7)))),
        ("number", "foam_h15_setting_1_14"),
        ("time", "foam_h15_setting_1_76"),
        *(("button", f"foam_h15_command_{c}") for c in (
            "start_self_clean", "resume_self_clean", "stop_self_clean",
            "start_self_dry", "stop_self_dry", "reset_front_brush", "reset_filter")),
    }


def test_every_control_is_named_by_a_translation(component, foam):
    for entity in _all(component, foam).values():
        assert entity._attr_translation_key, entity._attr_unique_id
        assert not getattr(entity, "_attr_name", None), entity._attr_unique_id


def test_states_match_the_report(component, foam):
    entities = _all(component, foam)
    asyncio.run(foam.background.pop("dreame_foamwash_settings_read"))
    selects = {i: e.current_option for (p, i), e in entities.items() if p == "select"}
    assert selects == {
        "foam_h15_setting_16_7": "personalized", "foam_h15_setting_16_1": "standard",
        "foam_h15_setting_16_2": "high", "foam_h15_setting_1_8": "deep",
        "foam_h15_setting_1_10": "high_speed", "foam_h15_setting_1_67": "normal",
        "foam_h15_setting_26_3": "medium", "foam_h15_setting_1_77": "off",
        "foam_h15_setting_1_17": "french",
    }
    on = {i.removeprefix("foam_h15_setting_") for (p, i), e in entities.items() if p == "switch" and e.is_on}
    assert on == {"16_6", "1_84", "1_7", "1_9", "26_1", "26_2", "24_1_bit_4"}
    assert entities[("number", "foam_h15_setting_1_14")].native_value == 2
    assert all(e.available for (p, _), e in entities.items() if p != "button")


@pytest.mark.parametrize(("key", "value", "plan"), [
    # The app's batches for this model.
    ((16, 7), 1, {(16, 7): 1, (16, 1): 1, (16, 2): 2, (16, 6): 1}),
    ((16, 7), 4, {(16, 7): 4, (16, 1): 2, (16, 2): 2, (16, 6): 1}),
    ((16, 1), 3, {(16, 1): 3, (16, 2): 3, (16, 7): 4, (16, 6): 1}),
    ((16, 2), 2, {(16, 1): 2, (16, 2): 2, (16, 7): 4, (16, 6): 1}),
    ((1, 8), 4, {(1, 8): 4, (1, 10): 1, (1, 81): 4, (1, 82): 1, (1, 75): 4, (1, 83): 1}),
    ((1, 10), 3, {(1, 8): 3, (1, 10): 3, (1, 81): 3, (1, 82): 3, (1, 75): 3, (1, 83): 3}),
    ((1, 67), 4, {(1, 67): 4}),
    ((26, 3), 2, {(26, 3): 2}),
    ((1, 17), 26, {(1, 17): 26}),
    ((1, 14), 30, {(1, 14): 30}),
    ((1, 76), 28800, {(1, 76): 28800, (1, 77): 0}),
    ((1, 77), 11111, {(1, 76): 0, (1, 77): 11111}),
])
def test_write_plans(key, value, plan):
    assert build_h15_write_plan(key, value, PROPS, profile_key=FOAM) == plan


@pytest.mark.parametrize(("key", "value"), [
    ((16, 7), 3), ((16, 8), 1), ((16, 2), 1), ((1, 8), 5), ((1, 10), 2),
    ((1, 67), 3), ((23, 1), 1), ((27, 1), 0), ((24, 1), 8), ((1, 17), 15), ((1, 11), 0),
])
def test_what_the_app_does_not_offer_is_refused(key, value):
    with pytest.raises(ValueError, match="H15"):
        build_h15_write_plan(key, value, PROPS, profile_key=FOAM)


@pytest.mark.parametrize(("key", "value", "missing"), [
    ((16, 1), 3, (16, 2)), ((16, 2), 2, (16, 1)), ((1, 8), 4, (1, 10)), ((1, 10), 3, (1, 8)),
])
@pytest.mark.parametrize("reported", [None, -1])
def test_an_unknown_companion_is_never_guessed(key, value, missing, reported):
    with pytest.raises(ValueError, match="unknown"):
        build_h15_write_plan(key, value, {**PROPS, missing: reported}, profile_key=FOAM)


@pytest.mark.parametrize(("current", "bit", "on", "written"), [
    (15, 1, True, 13), (13, 1, False, 15), (15, 0, True, 14), (15, 2, True, 11), (8, 4, False, 24),
])
def test_lifting_arm_bits(current, bit, on, written):
    """15 = custom only, 13 = turbo + custom, 8 = all four (issue #19)."""
    plan = build_h15_write_plan(
        (24, 1), int(on), {(24, 1): current}, arm_bit=bit, profile_key=FOAM
    )
    assert plan == {(24, 1): written}


def test_lifting_arm_has_no_hot_water_mode_here_and_no_turbo_on_the_h15_pro_heat():
    for profile, bit in ((FOAM, 3), ("h15_pro_heat", 1)):
        with pytest.raises(ValueError, match="lifting arm"):
            build_h15_write_plan((24, 1), 1, {(24, 1): 15}, arm_bit=bit, profile_key=profile)


def test_moisture_protection_is_the_opposite_of_the_h15_pro_heat():
    assert PRO_HEAT_TABLES[FOAM].switch_settings[(26, 2)] == (1, 0)
    assert PRO_HEAT_TABLES["h15_pro_heat"].switch_settings[(26, 2)] == (0, 1)


@pytest.mark.parametrize(("suffix", "on", "off"), [
    ("26_2", 1, 0), ("26_1", 0, 1), ("1_7", 0, 1), ("1_9", 0, 1), ("1_84", 0, 1), ("16_6", 1, 0),
])
def test_switches_send_the_app_values(component, foam, suffix, on, off):
    switch = _entity(component, foam, "switch", f"setting_{suffix}")
    key = tuple(int(part) for part in suffix.split("_"))
    asyncio.run(switch.async_turn_off())
    assert _sent(foam) == {key: off}
    assert switch.is_on is False
    asyncio.run(switch.async_turn_on())
    assert _sent(foam) == {key: on}
    assert switch.is_on is True


def test_arm_switch_reads_the_vacuum_before_writing(component, foam):
    # The arm was changed in the app: turbo and custom.
    foam.device_values[(24, 1)] = 13
    asyncio.run(_entity(component, foam, "switch", "setting_24_1_bit_0").async_turn_on())
    assert _sent(foam) == {(24, 1): 12}


def test_schedule(component, foam):
    asyncio.run(_entity(component, foam, "switch", "setting_1_77_day_1").async_turn_on())
    assert _sent(foam) == {(1, 77): 1, (1, 76): 0}


# --- commands ---------------------------------------------------------------


def _state(**changes):
    names = {"state": (2, 1), "battery": (3, 1), "wash": (1, 8), "dry": (1, 10), "error": (4, 2)}
    return {**PROPS, **{names[name]: value for name, value in changes.items()}}


@pytest.mark.parametrize(("command", "props", "plan"), [
    ("start_self_clean", _state(), {(1, 1): 3}),
    ("start_self_clean", _state(state=15, wash=4), {(1, 1): 4}),
    ("start_self_clean", _state(state=7, wash=2, battery=20), {(1, 1): 2}),
    ("start_self_dry", _state(), {(1, 2): 1}),
    # 3, not 4 as on the H15 Pro Heat.
    ("start_self_dry", _state(dry=3, battery=10), {(1, 2): 3}),
    *(("resume_self_clean", _state(state=s, battery=5), {(1, 1): 1}) for s in (30, 31, 37)),
    ("resume_self_clean", _state(state=11), {(1, 1): 3}),
    *(("stop_self_clean", _state(state=s), {(1, 1): 0}) for s in (26, 27, 28, 30, 31, 32, 33, 36, 37)),
    *(("stop_self_dry", _state(state=s), {(1, 2): 0}) for s in (6, 23, 24, 25, 34, 35)),
])
def test_command_plans(command, props, plan):
    assert build_h15_command_plan(command, props, profile_key=FOAM) == plan


@pytest.mark.parametrize(("command", "props", "reason"), [
    # In use, switched off, washing, drying or paused.
    *((c, _state(state=s), "dock") for c in ("start_self_clean", "start_self_dry")
      for s in (1, 2, 3, 8, 10, 16, 19, 22, 27, 28, 34, 35, 11, 44)),
    ("start_self_clean", _state(battery=19), "20%"),
    ("resume_self_clean", _state(state=11, battery=19), "20%"),
    ("start_self_dry", _state(battery=9), "10%"),
    ("start_self_clean", _state(error=4096), "fault"),
    ("start_self_dry", _state(error=2048), "fault"),
    ("resume_self_clean", _state(state=31, error=4096), "fault"),
    ("resume_self_clean", _state(), "not paused"),
    ("resume_self_clean", _state(state=44), "not paused"),
    ("stop_self_clean", _state(), "not running"),
    ("stop_self_clean", _state(state=34), "not running"),
    ("stop_self_dry", _state(state=32), "not running"),
    ("start_self_clean", _state(wash=-1), "unknown"),
    ("start_self_clean", _state(wash=6), "Unknown self-cleaning mode"),
    ("start_self_dry", _state(dry=None), "unknown"),
    ("start_self_dry", _state(dry=4), "Unknown drying mode"),
    ("start_self_clean", _state(state=None), "unknown"),
    ("reset_back_brush", _state(), "Unknown device command"),
    ("move_forward", _state(), "Unknown device command"),
    # The life left was never reported.
    ("reset_filter", _state(), "unknown"),
    ("reset_front_brush", _state(), "unknown"),
])
def test_refused_commands(command, props, reason):
    with pytest.raises(ValueError, match=reason):
        build_foamwash_command_plan(command, props)


def test_super_speed_drying_on_the_h15_pro_heat_is_unchanged():
    props = {(1, 28): 4, (1, 10): 3, (3, 1): 90}
    assert build_h15_command_plan("start_self_dry", props) == {(1, 2): 4}


def test_button_uses_the_state_the_vacuum_answers(component, foam):
    start = _entity(component, foam, "button", "command_start_self_clean")
    assert start.available
    # Taken off its dock, and not known by the cloud yet.
    foam.device_values[(2, 1)] = 16
    with pytest.raises(component["button"].HomeAssistantError, match="dock"):
        asyncio.run(start.async_press())
    foam.api.set_h15_properties.assert_not_awaited()
    assert not start.available


def test_button_starts_then_checks_the_state(component, foam, monkeypatch):
    monkeypatch.setattr(component["coordinator"], "_STATE_CHECK_DELAYS", (0,))
    buttons = {n: _entity(component, foam, "button", f"command_{n}") for n in ("start_self_clean", "stop_self_clean")}
    asyncio.run(buttons["start_self_clean"].async_press())
    assert _sent(foam) == {(1, 1): 3}
    # Not pushed: the later check finds it.
    foam.device_values[(2, 1)] = 27
    asyncio.run(foam.background.pop("dreame_foamwash_state_check"))
    assert foam.data["status_group"] == "hot_water_self_cleaning"
    assert not buttons["start_self_clean"].available
    asyncio.run(buttons["stop_self_clean"].async_press())
    assert _sent(foam) == {(1, 1): 0}


def _instant_checks(component, monkeypatch, on_wait):
    """Replace the waits of the state check; on_wait(n) runs during the nth one."""
    waits = []

    async def sleep(delay):
        waits.append(delay)
        on_wait(len(waits))

    module = component["coordinator"]
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": sleep}))
    return waits


def _press_and_check(component, coord, command):
    asyncio.run(_entity(component, coord, "button", f"command_{command}").async_press())
    asyncio.run(coord.background.pop("dreame_foamwash_state_check"))


def test_state_is_checked_until_a_late_start_shows(component, foam, monkeypatch):
    def on_wait(n):
        if n == 3:
            foam.device_values[(2, 1)] = 34

    waits = _instant_checks(component, monkeypatch, on_wait)
    _press_and_check(component, foam, "start_self_dry")
    # Seen by the third check; the fourth one has nothing left to do.
    assert waits == [6, 10, 15, 30] and sum(waits) >= 60
    assert foam.props[(2, 1)] == 34
    assert _entity(component, foam, "button", "command_stop_self_dry").available


def test_state_check_uses_the_cloud_when_the_vacuum_does_not_answer(component, foam, monkeypatch):
    def on_wait(n):
        foam.api.get_properties = AsyncMock(return_value=[])
        foam.api.get_status_props = AsyncMock(return_value={"2.1": 34, "4.2": 0})

    waits = _instant_checks(component, monkeypatch, on_wait)
    _press_and_check(component, foam, "start_self_dry")
    assert waits == [6, 10]
    assert foam.props[(2, 1)] == 34


def test_state_check_prefers_the_vacuum_and_a_push_to_the_cloud(component, foam, monkeypatch):
    # The vacuum answers: the cloud, which can be late, is not asked.
    _instant_checks(component, monkeypatch, lambda n: None)
    foam.api.get_status_props = AsyncMock(return_value={"2.1": 34})
    _press_and_check(component, foam, "start_self_dry")
    foam.api.get_status_props.assert_not_awaited()
    assert foam.props[(2, 1)] == 4

    # Pushed while the cloud answers with an older state.
    async def late_cloud(_did, _keys):
        foam._apply_mqtt_state({(2, 1): 34})
        return {"2.1": 4}

    foam.api.get_properties = AsyncMock(return_value=[])
    foam.api.get_status_props = AsyncMock(side_effect=late_cloud)
    asyncio.run(foam._async_read_foamwash_state())
    assert foam.props[(2, 1)] == 34


def test_state_check_survives_errors_and_stops_with_the_entry(component, foam, monkeypatch):
    error = component["button"].DreameAPIError("offline")

    def on_wait(n):
        foam.api.get_properties = AsyncMock(side_effect=error)
        foam.api.get_status_props = AsyncMock(side_effect=error)
        foam.stopping = n == 3

    waits = _instant_checks(component, monkeypatch, on_wait)
    _press_and_check(component, foam, "start_self_dry")
    assert len(waits) == 3 and foam.props[(2, 1)] == 4


def test_a_new_command_replaces_the_running_check(component, foam):
    cancelled = []
    start = foam._start_background

    def start_task(coro, name):
        start(coro, name)
        return SimpleNamespace(cancel=lambda: cancelled.append(name), done=lambda: False)

    foam._start_background = start_task
    asyncio.run(foam.async_send_h15_command("start_self_clean"))
    assert cancelled == []
    asyncio.run(foam.async_send_h15_command("start_self_clean"))
    assert cancelled == ["dreame_foamwash_state_check"]


@pytest.mark.parametrize(("command", "settled", "waiting"), [
    ("start_self_clean", (26, 27, 36), (4, 7, 34, 31, None)),
    ("resume_self_clean", (26, 27), (30, 31, 37, 11)),
    ("start_self_dry", (34, 35, 23), (4, 7, 27, None)),
    ("stop_self_clean", (4, 7, 34), (26, 27, 31)),
    ("stop_self_dry", (4, 7), (34, 35)),
])
def test_when_a_command_is_settled(command, settled, waiting):
    assert all(foamwash_command_settled(command, s) for s in settled)
    assert not any(foamwash_command_settled(command, s) for s in waiting)


@pytest.mark.parametrize(("command", "reset", "left", "maximum"), [
    ("reset_front_brush", (6, 1), (6, 7), (6, 6)), ("reset_filter", (19, 1), (19, 3), (19, 2)),
])
def test_reset_buttons(component, command, reset, left, maximum):
    # Also while the vacuum is in use: the app has no condition.
    coord = _coordinator(component, {**PROPS, (2, 1): 22, left: 120, maximum: 3600})
    button = _entity(component, coord, "button", f"command_{command}")
    assert button.available
    coord.background.pop("dreame_foamwash_settings_read").close()

    async def send(_did, plan):
        coord.device_values[left] = 3600
        return True

    coord.api.set_h15_properties = AsyncMock(side_effect=send)
    asyncio.run(button.async_press())
    assert _sent(coord) == {reset: 1}
    assert coord.props[left] == 3600
    # Nothing to wait for, and the command itself is never kept as a value.
    assert coord.background == {} and reset not in coord.props


def test_rejected_command_is_reported(component, foam):
    foam.api.set_h15_properties.return_value = False
    with pytest.raises(component["button"].HomeAssistantError, match="rejected"):
        asyncio.run(_entity(component, foam, "button", "command_start_self_dry").async_press())


@pytest.mark.parametrize("command", sorted(set(H15_BUTTON_COMMANDS) - {
    "start_self_clean", "resume_self_clean", "stop_self_clean", "start_self_dry", "stop_self_dry",
    "reset_front_brush", "reset_filter"}))
def test_other_h15_commands_are_not_sent(foam, command):
    with pytest.raises(ValueError, match="Unsupported"):
        asyncio.run(foam.async_send_h15_command(command))
    foam.api.set_h15_properties.assert_not_awaited()


# --- where the values come from ---------------------------------------------


def test_the_vacuum_wins_over_the_cloud_cache(component):
    coord = _coordinator(component, cache={**PROPS, (1, 67): 2, (24, 1): 8})
    # The arm never comes from the cache, even as an answer to another key.
    assert "24.1" not in coord.api.get_status_props.await_args.args[1]
    assert (24, 1) not in coord.props
    assert coord.props[(1, 67)] == 2
    asyncio.run(coord.background.pop("dreame_foamwash_settings_read"))
    assert (coord.props[(1, 67)], coord.props[(24, 1)]) == (5, 15)
    asyncio.run(_refresh(coord))
    assert coord.props[(1, 67)] == 5


def test_a_setting_pushed_during_the_read_is_kept(foam):
    async def old_values(_did, keys):
        foam._apply_mqtt_state({(26, 2): 0})
        return {key: PROPS[key] for key in keys if key in PROPS}

    foam.api.read_properties = AsyncMock(side_effect=old_values)
    asyncio.run(foam.background.pop("dreame_foamwash_settings_read"))
    assert foam.props[(26, 2)] == 0


def test_settings_read_never_asks_for_the_last_clean_or_the_serial_number(foam):
    asyncio.run(foam.background.pop("dreame_foamwash_settings_read"))
    asked = set(foam.api.read_properties.await_args.args[1])
    assert not asked & {(1, 5), (1, 47), (1, 64), (1, 54)}


def test_settings_are_read_again_only_after_a_delay(foam):
    async def done():
        return None

    name = "dreame_foamwash_settings_read"
    foam.background.pop(name).close()
    foam._foamwash_read_task = None
    foam._apply_mqtt_state({(3, 1): 85})
    assert name not in foam.background
    foam._foamwash_read_at -= timedelta(minutes=11)
    foam._apply_mqtt_state({(3, 1): 84})
    assert name in foam.background


def test_moisture_protection_is_not_assumed_when_unknown(component):
    known = {k: v for k, v in PROPS.items() if k != (26, 2)}
    coord = _coordinator(component, known)
    assert (26, 2) not in coord.props
    assert _entity(component, coord, "switch", "setting_26_2").is_on is None
    for coro in coord.background.values():
        coro.close()


@pytest.mark.parametrize(("model", "platforms"), [
    ("dreame.hold.w2506", {"button": 1}), ("dreame.hold.unknown", {}),
])
def test_other_models_keep_their_controls(component, model, platforms):
    coord = _coordinator(component, model=model)
    assert coord.background == {}
    found = {p: len(_entities(component, coord, p)) for p in ("button", "switch", "select", "number", "time") if p in coord.profile.platforms}
    assert found == platforms
    asked = set(coord.api.get_status_props.await_args.args[1])
    assert "26.2" not in asked


@pytest.mark.parametrize("value", [2, 9])
def test_a_hot_water_value_locks_nothing(component, value):
    """The model has no hot water mode, whatever it reports in 16.8."""
    coord = _coordinator(component, {**PROPS, (16, 8): value})
    coord.props[(16, 8)] = value
    coord.data = coord._build_data()
    suction = _entity(component, coord, "select", "setting_16_1")
    assert suction.available
    asyncio.run(suction.async_select_option("strong"))
    assert _sent(coord) == {(16, 1): 3, (16, 2): 3, (16, 7): 4, (16, 6): 1}
    asyncio.run(_entity(component, coord, "select", "setting_16_2").async_select_option("standard"))
    assert _sent(coord) == {(16, 1): 2, (16, 2): 2, (16, 7): 4, (16, 6): 1}
    asked = {
        (row["siid"], row["piid"])
        for call in coord.api.get_properties.await_args_list for row in call.args[1]
    }
    assert (16, 1) in asked and (16, 8) not in asked
    for coro in coord.background.values():
        coro.close()


def test_a_late_vacuum_does_not_lose_the_first_schedule_day(component, monkeypatch, foam):
    """The days share one value: an old one read back would be written again."""
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", no_wait)

    async def scenario():
        # The vacuum applies the change late: it still reports the old days.
        await foam.async_set_h15_schedule_day(1, True)
        if (read_back := foam.background.pop("dreame_read_back", None)) is not None:
            await read_back
        assert foam.data["1.77"] == 1
        # It does not answer the read made before the second change.
        foam.api.get_properties = AsyncMock(return_value=[])
        await foam.async_set_h15_schedule_day(2, True)

    asyncio.run(scenario())
    assert foam.api.set_h15_properties.await_args.args[1][(1, 77)] == 11


@pytest.mark.parametrize("during", ["snapshot", "properties"])
def test_poll_keeps_the_activity_read_from_the_vacuum_meanwhile(foam, during):
    """The cloud still says charging (4) while the vacuum is self-cleaning."""
    foam.device_values[(2, 1)] = 26

    async def direct_read():
        await foam._async_read_control_properties({(2, 1), (4, 2)})

    async def snapshot(_did):
        if during == "snapshot":
            await direct_read()
        return {"online": True, "status": 4, "battery": 86}

    async def cache(_did, _keys):
        if during == "properties":
            await direct_read()
        return {"2.1": 4, "3.1": 80}

    foam.api.get_device_snapshot = snapshot
    foam.api.get_status_props = cache
    asyncio.run(_refresh(foam))
    assert foam.data["2.1"] == 26
    assert foam.data["3.1"] == 80
    # The next poll is newer than that read.
    during = None
    asyncio.run(_refresh(foam))
    assert foam.data["2.1"] == 4
