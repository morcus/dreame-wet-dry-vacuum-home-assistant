"""What happens once the vacuum is added: cloud errors, live changes, controls."""
from __future__ import annotations

import time

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError

from .conftest import FakeMqtt, add_vacuum, entity_id, settle, state

H14 = "dreame.hold.w2306e"
H15_PRO_HEAT = "dreame.hold.w2449e"
FOAMWASH = "dreame.hold.w2515e"
T16_STEAM = "dreame.hold.w2619e"


async def test_cloud_down_at_startup_is_tried_again(hass, connect):
    cloud = connect(H14)
    entry = await add_vacuum(hass)
    cloud.down = True
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_expired_token_is_renewed_and_reaches_mqtt(hass, connect, problems):
    cloud = connect(H14)
    entry = await add_vacuum(hass)
    cloud.expire_token()
    cloud.props["3.1"] = 42
    await entry.runtime_data.async_refresh()
    assert state(hass, "sensor", "3.1") == "42"
    assert cloud.logins == 3  # adding, setup, renewal
    assert FakeMqtt.last.password == "secret-token-3"
    assert problems() == []


async def test_cloud_outage_while_running(hass, connect):
    """The live connection still works: the last values stay, then resume."""
    cloud = connect(H14)
    entry = await add_vacuum(hass)
    cloud.down = True
    await entry.runtime_data.async_refresh()
    assert state(hass, "sensor", "3.1") == "97"
    cloud.down = False
    cloud.props["3.1"] = 50
    await entry.runtime_data.async_refresh()
    assert state(hass, "sensor", "3.1") == "50"


async def test_value_pushed_by_the_vacuum(hass, connect):
    connect(H14)
    await add_vacuum(hass)
    # From another thread, as the real MQTT client does.
    await hass.async_add_executor_job(lambda: FakeMqtt.last.push(p3_1=55))
    await settle(hass)
    assert state(hass, "sensor", "3.1") == "55"


@pytest.mark.parametrize(
    ("model", "domain", "key", "service", "data", "sent"),
    [
        (H14, "switch", "light_control", "turn_off", {}, {"1.3": 0}),
        (H14, "select", "self_clean_mode", "select_option", {"option": "deep"}, {"1.8": 3}),
        (H14, "number", "volume", "set_value", {"value": 60}, {"1.14": 60}),
        (H14, "time", "time_dry_time", "set_value", {"time": "10:30:00"}, {"1.12": 37800}),
        (H14, "button", "start_self_clean", "press", {}, {"1.1": 1}),
        (H15_PRO_HEAT, "number", "h15_setting_1_14", "set_value", {"value": 1}, {"1.14": 30}),
        (H15_PRO_HEAT, "switch", "h15_setting_1_9", "turn_on", {}, {"1.9": 0}),
        # The app sends the details of the self-cleaning mode with it.
        (
            H15_PRO_HEAT, "select", "h15_setting_1_8", "select_option", {"option": "Deep-Clean"},
            {"1.8": 3, "1.10": 3, "1.75": 3, "1.81": 3, "1.82": 3, "1.83": 3},
        ),
        (FOAMWASH, "button", "h15_command_reset_filter", "press", {}, {"19.1": 1}),
        (FOAMWASH, "time", "h15_setting_1_76", "set_value", {"time": "10:30:00"}, {"1.76": 37800}),
        # The water level belongs to the custom mode: the app sends all of it.
        (
            T16_STEAM, "select", "h15_setting_16_2", "select_option", {"option": "standard"},
            {"16.1": 1, "16.2": 2, "16.6": 1, "16.7": 4},
        ),
    ],
)
async def test_control(hass, connect, problems, model, domain, key, service, data, sent):
    cloud = connect(model)
    await add_vacuum(hass)
    target = {"entity_id": entity_id(hass, domain, key)}
    await hass.services.async_call(domain, service, {**target, **data}, blocking=True)
    assert cloud.writes == [sent]
    assert problems() == []


async def test_control_while_the_cloud_is_down(hass, connect):
    """The user sees an error, and the setting does not change on screen."""
    cloud = connect(H14)
    await add_vacuum(hass)
    before = state(hass, "number", "volume")
    cloud.down = True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", "volume"), "value": 40},
            blocking=True,
        )
    assert cloud.writes == []
    assert state(hass, "number", "volume") == before


async def test_change_made_in_the_app_arrives_from_the_cloud(hass, connect, problems):
    """T16 Pro Steam: neither pushed nor read from a silent vacuum (issue #17)."""
    cloud = connect(T16_STEAM)
    entry = await add_vacuum(hass)
    await entry.runtime_data.async_refresh()
    switch = {"entity_id": entity_id(hass, "switch", "h15_setting_1_9")}
    await hass.services.async_call("switch", "turn_on", switch, blocking=True)
    cloud.vacuum_answers = False
    # An old cached value does not replace what Home Assistant knows.
    cloud.props["1.9"] = 1
    await entry.runtime_data.async_refresh()
    assert state(hass, "switch", "h15_setting_1_9") == "on"
    # The app changes it a minute later.
    cloud.dates["1.9"] = int((time.time() + 60) * 1000)
    await entry.runtime_data.async_refresh()
    assert state(hass, "switch", "h15_setting_1_9") == "off"
    assert problems() == []
