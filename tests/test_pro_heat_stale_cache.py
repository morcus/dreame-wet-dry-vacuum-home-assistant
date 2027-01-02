"""H15 / T16: an old cloud cache never replaces a setting the device reported."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

MODELS = ["dreame.hold.w2449e", "dreame.hold.w2625l", "dreame.hold.w2619e"]
DETERGENT = (1, 67)


def _coordinator(component, model, cache=None):
    api = SimpleNamespace(
        get_status_props=AsyncMock(return_value=cache or {}),
        get_properties=AsyncMock(return_value=[]),
        set_h15_properties=AsyncMock(return_value=True),
        get_device_snapshot=AsyncMock(return_value={"online": True}),
        access_token="tok",
        dates={},
    )

    async def rows(did, keys):
        values = await api.get_status_props(did, keys)
        return {key: (value, api.dates.get(key)) for key, value in values.items()}

    api.get_status_rows = rows
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "dev", {"model": model}
    )
    coord._start_background = lambda coro, name: coro.close()
    return coord


def _poll(coord, *keys):
    coord._h15_discovery_done = True
    coord._h15_poll_keys = list(keys)
    asyncio.run(coord._async_poll_h15_properties(coord._prop_seq))


@pytest.mark.parametrize("model", MODELS)
def test_poll_keeps_a_setting_written_from_home_assistant(component, model):
    coord = _coordinator(component, model, {"1.67": 2})
    asyncio.run(coord.async_set_h15_setting(DETERGENT, 3 if "w2449" in model else 5))
    written = coord.props[DETERGENT]
    assert written != 2
    _poll(coord, "1.67")
    assert coord.props[DETERGENT] == written


@pytest.mark.parametrize("model", MODELS)
def test_poll_keeps_a_setting_pushed_by_the_device(component, model):
    coord = _coordinator(component, model, {"1.67": 2})
    coord._apply_mqtt_state({DETERGENT: 3})
    _poll(coord, "1.67")
    assert coord.props[DETERGENT] == 3


def test_cache_still_fills_unreported_settings_and_updates_telemetry(component):
    coord = _coordinator(component, MODELS[2], {"1.67": 2, "3.1": 55, "6.7": 3000})
    coord._apply_mqtt_state({(3, 1): 80, (6, 7): 3500})
    _poll(coord, "1.67", "3.1", "6.7")
    assert coord.props[DETERGENT] == 2
    assert coord.props[(3, 1)] == 55
    assert coord.props[(6, 7)] == 3000
    # Not reported by the device: a newer cache value may still replace it.
    coord.api.get_status_props.return_value = {"1.67": 4}
    _poll(coord, "1.67")
    assert coord.props[DETERGENT] == 4


def test_a_change_made_in_the_app_still_arrives(component):
    coord = _coordinator(component, MODELS[2])
    asyncio.run(coord.async_set_h15_setting(DETERGENT, 5))
    coord._apply_h15_values({"1.67": 6}, min_seq=coord._prop_seq)
    assert coord.props[DETERGENT] == 6
    coord._apply_mqtt_state({DETERGENT: 4})
    assert coord.props[DETERGENT] == 4


def _restore(coord, values):
    coord._h15_settings_store = SimpleNamespace(
        async_load=AsyncMock(return_value={"values": values}),
        async_delay_save=lambda data, delay: None,
    )
    asyncio.run(coord._async_restore_h15_settings())


@pytest.mark.parametrize("model", MODELS)
def test_startup_cache_does_not_replace_restored_settings(component, model):
    coord = _coordinator(component, model, {"1.67": 2, "3.1": 70})
    _restore(coord, {"1.67": 3})
    # First poll (T16: quick seed), then the full scan, with a sleeping vacuum.
    asyncio.run(coord._async_poll_h15_properties(coord._prop_seq))
    asyncio.run(coord._async_discover_h15_properties())
    assert coord.props[DETERGENT] == 3
    assert coord.props[(3, 1)] == 70


@pytest.mark.parametrize("during", ["snapshot", "properties"])
@pytest.mark.parametrize(
    ("model", "discovered"),
    # Before the full scan, only the T16 reads the cache.
    [*((model, True) for model in MODELS), *((model, False) for model in MODELS[1:])],
)
def test_poll_keeps_an_activity_pushed_meanwhile(component, model, discovered, during):
    """The cloud still says charging (15) while the vacuum is self-cleaning."""
    coord = _coordinator(component, model)
    coord._h15_discovery_done = discovered
    coord._h15_poll_keys = ["1.28", "2.1", "3.1"]
    coord.props.update({(1, 28): 15, (2, 1): 15, (3, 1): 90})

    async def snapshot(_did):
        if during == "snapshot":
            coord._apply_mqtt_state({(1, 28): 26, (2, 1): 26})
        return {"online": True, "status": 15, "battery": 80}

    async def cache(_did, keys, **_kwargs):
        if during == "properties":
            coord._apply_mqtt_state({(1, 28): 26, (2, 1): 26})
        values = {"1.28": 15, "2.1": 15, "3.1": 80}
        return {key: values[key] for key in keys if key in values}

    coord.api.get_device_snapshot = snapshot
    coord.api.get_status_props = cache
    data = asyncio.run(coord._async_update_data())
    assert (data["1.28"], data["2.1"]) == (26, 26)
    # What the vacuum did not push is still refreshed.
    assert data["3.1"] == 80
    # The next poll is newer than that message.
    during = None
    data = asyncio.run(coord._async_update_data())
    assert (data["1.28"], data["2.1"]) == (15, 15)


def test_scan_prefers_the_answer_of_the_device(component):
    coord = _coordinator(component, MODELS[2], {"1.67": 2})
    _restore(coord, {"1.67": 3})
    coord._get_h15_targeted_live_props = AsyncMock(return_value={"1.67": 6})
    asyncio.run(coord._async_discover_h15_properties())
    assert coord.props[DETERGENT] == 6


def test_only_reported_settings_are_saved(component):
    coord = _coordinator(component, MODELS[2], {"1.67": 2})
    saved = {}
    coord._h15_settings_store = SimpleNamespace(
        async_delay_save=lambda data, delay: saved.update(data=data)
    )
    coord._apply_mqtt_state({(1, 10): 3})
    _poll(coord, "1.67")
    assert coord.props[DETERGENT] == 2
    assert saved["data"]() == {"values": {"1.10": 3}}


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("online", [True, False])
def test_poll_reads_the_settings_from_the_device_without_mqtt(component, model, online):
    coord = _coordinator(component, model, {"3.1": 50})
    scheduled = []
    coord._start_background = lambda coro, name: scheduled.append(name) or coro.close()
    coord.snapshot = {"online": online}
    _poll(coord, "3.1")
    assert scheduled == (["dreame_h15_awake_refresh"] if online else [])


@pytest.mark.parametrize("model", MODELS)
def test_every_protected_setting_is_read_from_the_device(component, model):
    """A setting the cache cannot update must have another way to arrive."""
    from custom_components.dreame_wet_dry_vacuum.const import H15_TARGETED_KEYS

    coord = _coordinator(component, model)
    tables = coord.profile.settings
    read_live = set(tables.live_control_keys) or set(H15_TARGETED_KEYS)
    assert {(1, 8), (1, 75), (1, 81)} | set(tables.control_keys) <= read_live


H15 = MODELS[0]


def test_h15_poll_picks_up_a_setting_the_cloud_learned_after_the_first_scan(component):
    from custom_components.dreame_wet_dry_vacuum.const import H15_TARGETED_KEYS

    coord = _coordinator(component, H15, {"3.1": 100, "26.3": 3, "1.76": 0, "1.54": 22})
    added = []
    coord.new_prop_callback = added.append
    _poll(coord, "3.1")
    asked = [key for call in coord.api.get_status_props.await_args_list for key in call.args[1]]
    assert len(asked) == len(set(asked))
    # Every known property but the lifting arm, whose switches write it back.
    assert set(asked) == {f"{s}.{p}" for s, p in H15_TARGETED_KEYS if (s, p) != (24, 1)}
    assert coord.props[(26, 3)] == 3
    assert coord.props[(1, 76)] == 0
    assert (1, 54) in added[0]


def test_h15_poll_still_never_replaces_a_reported_setting(component):
    coord = _coordinator(component, H15, {"1.17": 2})
    asyncio.run(coord.async_set_h15_setting((1, 17), 4))
    _poll(coord, "3.1")
    assert coord.props[(1, 17)] == 4


@pytest.mark.parametrize("model", MODELS[1:])
def test_t16_poll_also_asks_for_its_own_settings(component, model):
    coord = _coordinator(component, model, {"3.1": 100, "16.7": 3, "1.14": 60})
    coord.props[(1, 14)] = 30
    coord._trusted_keys.add((1, 14))
    _poll(coord, "3.1", "80.1")
    asked = [key for call in coord.api.get_status_props.await_args_list for key in call.args[1]]
    settings = {f"{s}.{p}" for s, p in coord.profile.settings.live_control_keys}
    assert len(asked) == len(set(asked))
    assert set(asked) == {"3.1", "80.1"} | settings
    assert coord.props[(16, 7)] == 3
    # A setting the vacuum reported is not replaced by the cache.
    assert coord.props[(1, 14)] == 30


@pytest.mark.parametrize(
    ("discovered", "state", "attempts"), [(True, 15, 3), (True, 7, 1), (False, 15, 1)]
)
def test_h15_settings_are_read_first_with_retries_while_awake(component, discovered, state, attempts):
    from custom_components.dreame_wet_dry_vacuum.const import (
        H15_TARGETED_KEYS,
        LAST_CLEAN_KEYS,
    )

    coord = _coordinator(component, H15)
    coord.props[(1, 28)] = state
    coord._h15_discovery_done = discovered
    coord.api.read_properties = AsyncMock(return_value={(1, 17): 4})
    coord.api.get_properties.return_value = [{"siid": 3, "piid": 1, "code": 0, "value": 90}]
    live = asyncio.run(coord._get_h15_targeted_live_props())
    assert live == {"1.17": 4, "3.1": 90}
    call = coord.api.read_properties.await_args
    settings = call.args[1]
    assert call.kwargs == {"chunk_size": 8, "attempts": attempts}
    assert set(settings) == coord.profile.settings.control_keys
    others = [
        (row["siid"], row["piid"])
        for c in coord.api.get_properties.await_args_list for row in c.args[1]
    ]
    assert sorted([*settings, *others]) == sorted(set(H15_TARGETED_KEYS) - LAST_CLEAN_KEYS)


T16 = MODELS[1:]


def _ms(seconds_from_now):
    """Return a date as the cloud sends it."""
    return int((datetime.now(UTC) + timedelta(seconds=seconds_from_now)).timestamp() * 1000)


def _poll_twice(coord, key, old, new):
    """Poll with (value, date) old, then new, in the cache."""
    for value, date in (old, new):
        coord.api.get_status_props.return_value = {key: value}
        coord.api.dates = {key: date}
        _poll(coord, key)


@pytest.mark.parametrize("model", T16)
@pytest.mark.parametrize("known", ["write", "mqtt", "read", "restored"])
def test_t16_takes_a_newer_setting_from_the_cache(component, model, known):
    """Changed in the app, which the vacuum does not always push (issue #17)."""
    coord = _coordinator(component, model)
    saved = {}
    if known == "write":
        asyncio.run(coord.async_set_h15_setting(DETERGENT, 5))
    elif known == "mqtt":
        coord._apply_mqtt_state({DETERGENT: 5})
    elif known == "read":
        coord._apply_h15_values({"1.67": 5})
    else:
        _restore(coord, {"1.67": 5})
    coord._h15_settings_store = SimpleNamespace(
        async_delay_save=lambda data, delay: saved.update(data=data)
    )
    _poll_twice(coord, "1.67", (2, _ms(-600)), (6, _ms(60)))
    assert coord.props[DETERGENT] == 6
    # Kept over a restart like any value the vacuum gave.
    assert saved["data"]()["values"]["1.67"] == 6
    # The same date again is not newer than what the vacuum says since.
    coord._apply_h15_values({"1.67": 4})
    _poll(coord, "1.67")
    assert coord.props[DETERGENT] == 4


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Saved before Home Assistant got its value, or too close to tell.
        ((2, -600), (6, -300)),
        ((2, -600), (6, 5)),
        # The date did not move since the previous poll.
        ((6, 60), (6, 60)),
        # No such setting on this model.
        ((2, -600), (-1, 60)),
        # No date, or one that cannot be read.
        ((2, None), (6, None)),
        ((2, "x"), (6, "x")),
    ],
)
def test_t16_keeps_its_value_over_a_doubtful_cache(component, old, new):
    coord = _coordinator(component, T16[1])
    coord._apply_mqtt_state({DETERGENT: 5})
    dates = {
        offset: _ms(offset) if isinstance(offset, int) else offset
        for offset in (old[1], new[1])
    }
    _poll_twice(coord, "1.67", (old[0], dates[old[1]]), (new[0], dates[new[1]]))
    assert coord.props[DETERGENT] == 5


def test_t16_newer_cache_never_replaces_a_value_pushed_during_the_poll(component):
    coord = _coordinator(component, T16[1], {"1.67": 2})
    coord.api.dates = {"1.67": _ms(-600)}
    coord._apply_mqtt_state({DETERGENT: 5})
    _poll(coord, "1.67")

    async def pushed_meanwhile(_did, _keys):
        coord._apply_mqtt_state({DETERGENT: 4})
        return {"1.67": 6}

    coord.api.get_status_props = pushed_meanwhile
    coord.api.dates = {"1.67": _ms(60)}
    _poll(coord, "1.67")
    assert coord.props[DETERGENT] == 4


def test_h15_does_not_use_the_dates_of_the_cache(component):
    coord = _coordinator(component, H15)
    coord.api.get_status_rows = None  # Would fail if called.
    asyncio.run(coord.async_set_h15_setting(DETERGENT, 3))
    _poll_twice(coord, "1.67", (2, _ms(-600)), (4, _ms(60)))
    assert coord.props[DETERGENT] == 3
