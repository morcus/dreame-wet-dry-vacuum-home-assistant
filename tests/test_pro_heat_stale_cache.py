"""H15 / T16: the cloud cache never replaces a setting the device reported."""
import asyncio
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
    )
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "dev", {"model": model}
    )
    coord._start_background = lambda coro, name: coro.close()
    return coord


def _poll(coord, *keys):
    coord._h15_discovery_done = True
    coord._h15_poll_keys = list(keys)
    asyncio.run(coord._async_poll_h15_properties())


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
    asyncio.run(coord._async_poll_h15_properties())
    asyncio.run(coord._async_discover_h15_properties())
    assert coord.props[DETERGENT] == 3
    assert coord.props[(3, 1)] == 70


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
