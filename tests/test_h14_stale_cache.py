"""H14 settings: the cloud cache must not bring back stale values.

The cache often holds the last command sent rather than the device's real
setting. Once the device (direct read or MQTT) or an accepted HA write gave a
setting, the cache must not overwrite it; changes made in the Dreamehome app
still arrive through the direct read and MQTT.
"""
import asyncio
import types
from unittest.mock import AsyncMock

import pytest


def _h14(component, cache, live=None, model="dreame.hold.w2306e"):
    api = types.SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": True, "battery": 80}),
        get_status_props=AsyncMock(return_value=dict(cache)),
        read_properties=AsyncMock(return_value=dict(live or {})),
        set_property=AsyncMock(return_value=True),
        access_token="tok",
    )
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "test-device", {"model": model, "did": "test-device"}
    )
    coordinator._initial_record_used = True
    # Collect background tasks instead of scheduling them on a real loop.
    coordinator.background = []
    coordinator._start_background = lambda coro, name: coordinator.background.append(coro)
    return coordinator, api


def _poll(coordinator, *, run_live_read=True):
    asyncio.run(coordinator._async_update_data())
    if run_live_read:
        while coordinator.background:
            asyncio.run(coordinator.background.pop(0))
    else:
        for coro in coordinator.background:
            coro.close()
        coordinator.background.clear()


def test_volume_set_from_ha_is_not_reverted_by_the_stale_cache(component):
    """The 2026-12-03 case: volume set to 0 in HA came back as 30 five minutes later."""
    coordinator, api = _h14(component, cache={"1.14": 30, "3.1": 80}, live={(1, 14): 30})
    _poll(coordinator)
    assert coordinator.props[(1, 14)] == 30

    asyncio.run(coordinator.async_set_prop(1, 14, 0))
    assert coordinator.props[(1, 14)] == 0

    # Next poll: the cache still says 30 and the sleeping device does not answer.
    api.read_properties.return_value = {}
    _poll(coordinator)
    assert coordinator.props[(1, 14)] == 0
    # Once the device answers, its value is used.
    api.read_properties.return_value = {(1, 14): 0}
    _poll(coordinator)
    assert coordinator.props[(1, 14)] == 0


def test_change_made_in_the_app_still_arrives_through_the_direct_read(component):
    coordinator, api = _h14(component, cache={"1.3": 1}, live={(1, 3): 1})
    _poll(coordinator)
    assert coordinator.props[(1, 3)] == 1

    # Light turned off in the app: the cache still says 1, the device says 0.
    api.read_properties.return_value = {(1, 3): 0}
    _poll(coordinator)
    assert coordinator.props[(1, 3)] == 0
    assert coordinator.data["1.3"] == 0


def test_write_the_device_did_not_apply_is_corrected_by_the_direct_read(component):
    """Detergent turned off in HA while asleep: the device still reports 1."""
    coordinator, _api = _h14(component, cache={"1.4": 1}, live={(1, 4): 1})
    _poll(coordinator)
    asyncio.run(coordinator.async_set_prop(1, 4, 0))
    assert coordinator.props[(1, 4)] == 0

    _poll(coordinator)  # the device answers 1: the write was not applied
    assert coordinator.props[(1, 4)] == 1


def test_cache_fills_settings_the_device_never_reported(component):
    coordinator, api = _h14(component, cache={"1.14": 30, "1.9": 0}, live={})
    _poll(coordinator)
    assert coordinator.props[(1, 14)] == 30
    assert coordinator.props[(1, 9)] == 0

    # Still untrusted: a newer cache value is taken.
    api.get_status_props.return_value = {"1.14": 60, "1.9": 0}
    _poll(coordinator)
    assert coordinator.props[(1, 14)] == 60


def test_read_started_before_a_write_does_not_restore_the_old_value(component):
    coordinator, api = _h14(component, cache={}, live={(1, 14): 30, (1, 3): 1})
    _poll(coordinator, run_live_read=False)
    asyncio.run(coordinator._async_update_data())
    in_flight = coordinator.background.pop()  # read scheduled, answer not back yet

    asyncio.run(coordinator.async_set_prop(1, 14, 60))
    asyncio.run(in_flight)  # answers with the old volume

    assert coordinator.props[(1, 14)] == 60
    assert coordinator.props[(1, 3)] == 1  # other settings from that read are kept

    # A read started after the write is trusted again.
    api.read_properties.return_value = {(1, 14): 0}
    _poll(coordinator)
    assert coordinator.props[(1, 14)] == 0


def test_mqtt_value_beats_the_cache(component):
    coordinator, _api = _h14(component, cache={"1.3": 1}, live={})
    _poll(coordinator)
    coordinator._apply_mqtt_state({(1, 3): 0})
    _poll(coordinator)
    assert coordinator.props[(1, 3)] == 0


def test_non_setting_values_still_follow_the_cache(component):
    """Battery, counters and status are not settings: the cache keeps updating them."""
    coordinator, api = _h14(component, cache={"3.1": 80, "1.54": 18}, live={})
    _poll(coordinator)
    coordinator._apply_mqtt_state({(1, 54): 18})
    api.get_status_props.return_value = {"3.1": 75, "1.54": 19}
    _poll(coordinator)
    assert coordinator.props[(3, 1)] == 75
    assert coordinator.props[(1, 54)] == 19


def _alert(component, coordinator, key):
    from custom_components.dreame_wet_dry_vacuum.const import ALERT_BINARY_SENSORS

    meta = next(meta for meta in ALERT_BINARY_SENSORS if meta["key"] == key)
    return component["binary_sensor"].DreameWetDryAlertBinary(coordinator, meta)


@pytest.mark.parametrize(
    ("key", "pair", "raw"),
    [("dirty_tank_not_clean", (4, 1), 256), ("dirty_tank_full", (4, 2), 4096)],
)
def test_alert_whose_end_was_not_pushed_is_cleared_by_the_direct_read(component, key, pair, raw):
    """The 2027-01-02 case: the cache kept "dirty tank needs cleaning" for days."""
    name = f"{pair[0]}.{pair[1]}"
    coordinator, api = _h14(component, cache={name: raw}, live={})
    _poll(coordinator)
    coordinator.data = coordinator._build_data()
    alert = _alert(component, coordinator, key)
    # The vacuum does not answer: the last known value stays.
    assert alert.is_on is True

    async def read(_device_id, keys):
        # Like the vacuum, answer only what was asked.
        return {asked: 0 for asked in keys if asked == pair}

    api.read_properties.side_effect = read
    _poll(coordinator)
    assert alert.is_on is False


def test_new_alert_in_the_cache_is_shown_after_a_direct_read(component):
    """Unlike the settings, an alert read once still follows the cache."""
    coordinator, api = _h14(component, cache={"4.1": 0}, live={(4, 1): 0})
    _poll(coordinator)
    assert coordinator.props[(4, 1)] == 0

    api.get_status_props.return_value = {"4.1": 256}
    api.read_properties.return_value = {}
    _poll(coordinator)
    assert coordinator.props[(4, 1)] == 256


def test_alert_pushed_during_a_direct_read_is_kept(component):
    coordinator, api = _h14(component, cache={"4.2": 0})

    async def read(_device_id, _keys):
        coordinator._apply_mqtt_state({(4, 2): 4096})
        return {(4, 1): 0, (4, 2): 0}  # 4.2 answered before the tank was full

    api.read_properties.side_effect = read
    _poll(coordinator)
    assert coordinator.props[(4, 2)] == 4096
    assert coordinator.props[(4, 1)] == 0


@pytest.mark.parametrize("model", ["dreame.hold.w9999x", "dreame.hold.w2449e"])
def test_other_models_do_not_use_the_h14_alert_read(component, model):
    coordinator, _api = _h14(component, cache={"4.1": 256}, model=model)
    coordinator._schedule_h14_live_read = lambda: pytest.fail("H14 read on another model")
    coordinator._async_poll_h15_properties = AsyncMock()
    coordinator._schedule_h15_extras = lambda: None
    coordinator._h15_settings_restored = True
    _poll(coordinator, run_live_read=False)
