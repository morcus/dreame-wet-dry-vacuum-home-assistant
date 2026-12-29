"""H15 Pro FoamWash telemetry observed on w2515e (read-only profile)."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


def _foamwash(component, model="dreame.hold.w2515e", **cache):
    api = SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": True, "status": 4, "battery": 77}),
        get_status_props=AsyncMock(return_value={"2.1": 4, "6.7": 3563, "19.3": 3567, **cache}),
        set_property=AsyncMock(return_value=True),
    )
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "foam", {"model": model}
    )
    asyncio.run(_refresh(coord))
    return coord


async def _refresh(coord):
    coord.async_set_updated_data(await coord._async_update_data())


def _entities(component, coord, platform):
    entities = []
    entry = SimpleNamespace(runtime_data=coord)
    asyncio.run(component[platform].async_setup_entry(None, entry, entities.extend))
    return entities


def test_foamwash_is_read_only(component):
    coord = _foamwash(component)
    assert coord.profile.platforms == ("sensor", "binary_sensor")
    assert not coord.profile.writable
    assert coord._h14_live_task is None
    assert not hasattr(_entities(component, coord, "binary_sensor")[0], "async_turn_on")
    coord.api.set_property.assert_not_awaited()


@pytest.mark.parametrize(
    ("code", "label", "charging"),
    [
        (4, "charging", True), (15, "charged", True), (2, "offline", False),
        (16, "mopping", False), (40, "mopping", False), (19, "mopping", False),
        (28, "hot_water_self_cleaning", False), (44, "self_cleaning_paused", False),
        (34, "drying", False), (35, "drying", False), (999, None, None),
    ],
)
def test_foamwash_status(component, code, label, charging):
    coord = _foamwash(component)
    status = next(s for s in _entities(component, coord, "sensor") if s._attr_unique_id == "foam_2.1")
    charger = _entities(component, coord, "binary_sensor")[1]
    coord._apply_mqtt_state({(2, 1): code})
    assert status.native_value == label
    assert label is None or label in status._attr_options
    assert status.extra_state_attributes["raw_value"] == code
    assert charger.is_on is charging


def test_foamwash_progress_and_consumables(component):
    coord = _foamwash(component)
    sensors = {s._attr_translation_key: s for s in _entities(component, coord, "sensor")}
    coord._apply_mqtt_state({(1, 29): 64, (1, 30): 35})
    assert sensors["level_washing"].native_value == 64
    assert sensors["level_drying"].native_value == 35
    assert sensors["consumable_front_brush"].native_value == 59.4
    assert sensors["consumable_filter"].extra_state_attributes["percent_remaining"] == 99


def test_foamwash_has_no_button_even_if_set_up(component):
    assert _entities(component, _foamwash(component), "button") == []


@pytest.mark.parametrize("code", [46, 48])
def test_foamwash_does_not_use_the_h15_mix_carpet_states(component, code):
    coord = _foamwash(component)
    status = next(s for s in _entities(component, coord, "sensor") if s._attr_unique_id == "foam_2.1")
    coord._apply_mqtt_state({(2, 1): code})
    assert status.native_value is None
    assert not any("carpet" in option for option in status._attr_options)


ALERTS = {
    "clean_water_empty": ("4.1", 1),
    "detergent_empty": ("4.1", 2),
    "needs_self_clean": ("4.1", 4),
    "dirty_tank_not_clean": ("4.1", 256),
    "dirty_tank_missing": ("4.2", 2048),
    "dirty_tank_full": ("4.2", 4096),
}


def _binary(component, coord):
    return {
        s._attr_translation_key: s for s in _entities(component, coord, "binary_sensor")
    }


def test_foamwash_binary_sensors_and_unique_ids(component):
    entities = _entities(component, _foamwash(component), "binary_sensor")
    assert {e._attr_unique_id for e in entities} == {
        f"foam_{key}" for key in ("online", "charging", "cleaning_solution_injection", *ALERTS)
    }
    assert len(entities) == 9


@pytest.mark.parametrize("name", ALERTS)
def test_foamwash_alerts_from_the_cloud_poll(component, name):
    key, bit = ALERTS[name]
    values = {"4.1": 0, "4.2": 0} | {key: bit}
    binary = _binary(component, _foamwash(component, **values))
    assert {alert for alert in ALERTS if binary[alert].is_on} == {name}


def test_foamwash_alerts_follow_mqtt_and_are_unknown_without_a_value(component):
    coord = _foamwash(component)
    binary = _binary(component, coord)
    assert all(binary[alert].is_on is None for alert in ALERTS)
    coord._apply_mqtt_state({(4, 1): 8, (4, 2): 0})
    assert binary["needs_self_clean"].is_on is True
    assert binary["clean_water_empty"].is_on is False
    coord._apply_mqtt_state({(4, 1): 0})
    assert binary["needs_self_clean"].is_on is False


@pytest.mark.parametrize("value", [-1, None, "bad"])
def test_foamwash_invalid_alert_value_is_unknown(component, value):
    coord = _foamwash(component, **{"4.1": value})
    assert _binary(component, coord)["clean_water_empty"].is_on is None


@pytest.mark.parametrize(("raw", "state"), [(0, True), (1, False), (-1, None), (None, None)])
def test_cleaning_solution_injection_is_inverted(component, raw, state):
    coord = _foamwash(component, **{"1.84": raw})
    assert _binary(component, coord)["cleaning_solution_injection"].is_on is state


def test_old_cloud_value_does_not_replace_the_pushed_injection_setting(component):
    coord = _foamwash(component, **{"1.84": 1, "17.10": 1186})
    injection = _binary(component, coord)["cleaning_solution_injection"]
    assert injection.is_on is False
    coord._apply_mqtt_state({(1, 84): 0})
    # The cache still holds 1; other values keep following it.
    coord.api.get_status_props.return_value = {"1.84": 1, "17.10": 1165}
    asyncio.run(_refresh(coord))
    assert injection.is_on is True
    assert coord.data["17.10"] == 1165


def _sensors(component, coord):
    return {s._attr_translation_key: s for s in _entities(component, coord, "sensor")}


def test_detergent_and_consumables_match_the_app(component):
    """Values and app display reported on the same day (issue #19)."""
    coord = _foamwash(component, **{"17.10": 1165, "17.9": 1200, "6.7": 3376, "19.3": 3388})
    sensors = _sensors(component, coord)
    percent, hours = sensors["consumable_detergent_percent"], sensors["consumable_detergent"]
    assert (percent.native_value, percent._attr_native_unit_of_measurement) == (97, "%")
    assert (hours.native_value, hours._attr_native_unit_of_measurement) == (19.4, "h")
    assert hours.extra_state_attributes["full_life_source"] == "device"
    assert percent._attr_unique_id == "foam_consumable_detergent_percent"
    assert hours._attr_unique_id == "foam_consumable_detergent"
    for name, shown in (("front_brush", 93), ("filter", 94)):
        assert sensors[f"consumable_{name}"].extra_state_attributes["percent_remaining"] == shown


@pytest.mark.parametrize("maximum", [None, 0, -1])
def test_detergent_percentage_is_never_guessed(component, maximum):
    coord = _foamwash(component, **{"17.10": 1165, "17.9": maximum})
    sensors = _sensors(component, coord)
    assert sensors["consumable_detergent_percent"].native_value is None
    assert sensors["consumable_detergent"].native_value == 19.4
    assert sensors["consumable_detergent"].extra_state_attributes == {"minutes_remaining": 1165}


@pytest.mark.parametrize("left", [None, -1])
def test_detergent_not_reported_is_unknown(component, left):
    sensors = _sensors(component, _foamwash(component, **{"17.10": left, "17.9": 1200}))
    assert sensors["consumable_detergent"].native_value is None
    assert sensors["consumable_detergent_percent"].native_value is None


@pytest.mark.parametrize("model", ["dreame.hold.w2506", "dreame.hold.w2506f", "dreame.hold.unknown"])
def test_other_models_do_not_get_the_foamwash_entities(component, model):
    coord = _foamwash(component, model, **{"4.1": 1, "1.84": 0, "17.10": 1165, "17.9": 1200})
    names = set(_binary(component, coord)) | set(_sensors(component, coord))
    assert not names & {
        "cleaning_solution_injection", "clean_water_empty", "needs_self_clean",
        "consumable_detergent", "consumable_detergent_percent",
    }


def test_h15_mix_still_reads_the_same_properties(component):
    coord = _foamwash(component, "dreame.hold.w2506")
    asked = set(coord.api.get_status_props.await_args.args[1])
    assert not asked & {"1.84", "4.1", "17.9", "17.10"}
