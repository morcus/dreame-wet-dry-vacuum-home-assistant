"""H15 Mix telemetry and self-cleaning sequences observed on w2506."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


def _mix(component, model="dreame.hold.w2506"):
    api = SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": True, "status": 4}),
        get_status_props=AsyncMock(return_value={"2.1": 4, "4.2": 0}),
        set_property=AsyncMock(return_value=True),
    )
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "mix", {"model": model}
    )

    async def refresh():
        coord.async_set_updated_data(await coord._async_update_data())

    coord.async_refresh = refresh
    asyncio.run(refresh())
    return coord


def _entities(component, coord, platform):
    entities = []
    entry = SimpleNamespace(runtime_data=coord)
    asyncio.run(component[platform].async_setup_entry(None, entry, entities.extend))
    return entities


@pytest.mark.parametrize("model", ["dreame.hold.w2506", "dreame.hold.w2506f"])
def test_mix_platforms_and_status(component, model):
    coord = _mix(component, model)
    assert coord.profile.platforms == ("sensor", "binary_sensor", "button")
    keys = coord.api.get_status_props.await_args.args[1]
    assert "4.2" in keys and "2.1" in keys
    assert "1.29" not in keys and "1.30" not in keys  # MQTT only
    assert coord._h14_live_task is None
    sensors = _entities(component, coord, "sensor")
    assert {s._attr_translation_key for s in sensors} == {
        "h15_mix_status", "battery", "work_mode", "level_washing", "level_drying",
        "total_clean_count", "last_clean_time", "last_clean_duration",
        "front_brush_left", "filter_left", "consumable_front_brush", "consumable_filter",
    }
    status = next(s for s in sensors if s._attr_unique_id == "mix_2.1")
    assert len(status._attr_options) == len(set(status._attr_options))
    online, charging, full = _entities(component, coord, "binary_sensor")
    button, = _entities(component, coord, "button")
    assert button._attr_translation_key == "start_self_clean"
    assert online.is_on and not full.is_on
    for code, label, ready in (
        (4, "charging", True), (26, "hot_water_self_cleaning", False),
        (23, "drying", False), (15, "charged", True), (999, None, False),
    ):
        coord._apply_mqtt_state({(2, 1): code, (1, 28): 4})
        assert status.native_value == label
        assert status.extra_state_attributes["raw_value"] == code
        assert charging.is_on is (ready if label else None)
        assert button.available is ready
    coord._apply_mqtt_state({(4, 2): 4097})
    assert full.is_on


@pytest.fixture
def mix_button(component, monkeypatch):
    monkeypatch.setattr(component["button"].asyncio, "sleep", AsyncMock())
    coord = _mix(component)
    button, = _entities(component, coord, "button")
    return button


@pytest.mark.parametrize(
    ("online", "status", "error", "reason"),
    [
        (False, 4, 0, "not_ready"),
        (True, 26, 0, "not_ready"),
        (True, 23, 0, "not_ready"),
        (True, 4, None, "not_ready"),
        (True, 4, -1, "not_ready"),
        (True, 4, 4097, "tank_full"),
    ],
)
def test_mix_blocked_press_never_writes(component, mix_button, online, status, error, reason):
    coord = mix_button.coordinator
    coord.snapshot["online"] = online
    coord._apply_mqtt_state({(2, 1): status, (4, 2): error})
    assert not mix_button.available
    with pytest.raises(component["error"]) as exc:
        asyncio.run(mix_button.async_press())
    assert exc.value.translation_key == f"h15_mix_{reason}"
    coord.api.set_property.assert_not_awaited()


def test_mix_observes_two_consecutive_active_states(mix_button):
    coord = mix_button.coordinator
    coord.api.get_status_props.side_effect = [
        {"2.1": code, "4.2": 0} for code in (4, 26, 4, 26, 26)
    ]
    asyncio.run(mix_button.async_press())
    coord.api.set_property.assert_awaited_once_with("mix", 1, 1, 1)
    assert coord.api.get_status_props.await_count == 6  # setup, preflight, four polls
    assert (1, 1) not in coord.props
    assert not mix_button.available


@pytest.mark.parametrize(
    ("observations", "reason"),
    [
        ([(26, 0), (11, 4096)], "tank_full"),
        ([(26, 0), (11, 0)], "paused"),
        ([(4, 0)] * 5, "unconfirmed"),
    ],
)
def test_mix_acknowledgement_is_not_success(component, mix_button, observations, reason):
    api = mix_button.coordinator.api
    api.get_status_props.side_effect = [
        {"2.1": status, "4.2": error} for status, error in [(4, 0), *observations]
    ]
    with pytest.raises(component["error"]) as exc:
        asyncio.run(mix_button.async_press())
    assert exc.value.translation_key == f"h15_mix_{reason}"
    api.set_property.assert_awaited_once()


def test_mix_rejection_does_not_wait_for_activity(component, mix_button):
    api = mix_button.coordinator.api
    api.set_property.return_value = False
    with pytest.raises(component["error"]) as exc:
        asyncio.run(mix_button.async_press())
    assert exc.value.translation_key == "h15_mix_rejected"
    assert api.get_status_props.await_count == 2  # setup and preflight


@pytest.mark.parametrize("reading", [{}, {"2.1": 4}, {"2.1": 23, "4.2": 0}, {"2.1": 4, "4.2": 4096}])
def test_mix_rechecks_state_before_writing(component, mix_button, reading):
    coord = mix_button.coordinator
    assert mix_button.available
    coord.api.get_status_props.return_value = reading
    with pytest.raises(component["error"]):
        asyncio.run(mix_button.async_press())
    coord.api.set_property.assert_not_awaited()


def test_mix_stale_status_never_confirms_start(component, mix_button):
    coord = mix_button.coordinator
    coord.api.get_device_snapshot.return_value = {"online": True}
    coord.api.get_status_props.side_effect = [
        {"2.1": 4, "4.2": 0}, {"2.1": 26, "4.2": 0}, *[{"4.2": 0} for _ in range(4)],
    ]
    with pytest.raises(component["error"]) as exc:
        asyncio.run(mix_button.async_press())
    assert exc.value.translation_key == "h15_mix_unconfirmed"


def test_mix_snapshot_only_fills_missing_properties(component):
    coord = _mix(component)
    coord.api.get_device_snapshot.return_value = {"online": True, "status": 23, "battery": 70}
    coord.api.get_status_props.return_value = {"3.1": 71, "4.2": 0}
    asyncio.run(coord.async_refresh())
    assert coord.data["status_group"] == "drying"
    assert coord.data["3.1"] == 71


def test_mix_live_full_tank_wins_over_in_flight_cloud_poll(component, mix_button):
    coord = mix_button.coordinator

    async def read_cache(*args):
        if not coord.api.set_property.await_count:
            return {"2.1": 4, "4.2": 0}
        coord._apply_mqtt_state({(2, 1): 11, (4, 2): 4096})
        return {"2.1": 26, "4.2": 0}

    coord.api.get_status_props.side_effect = read_cache
    with pytest.raises(component["error"]) as exc:
        asyncio.run(mix_button.async_press())
    assert exc.value.translation_key == "h15_mix_tank_full"
    assert coord.data["status_group"] == "self_cleaning_paused"
    assert coord.data["4.2"] == 4096
    assert not mix_button.available


def test_mix_overlapping_presses_only_send_once(component, mix_button):
    coord = mix_button.coordinator
    coord.api.get_status_props.side_effect = [
        {"2.1": code, "4.2": 0} for code in (4, 26, 26)
    ]

    async def during_write(*args):
        with pytest.raises(component["error"]) as exc:
            await mix_button.async_press()
        assert exc.value.translation_key == "h15_mix_not_ready"
        return True

    coord.api.set_property.side_effect = during_write
    asyncio.run(mix_button.async_press())
    coord.api.set_property.assert_awaited_once()
