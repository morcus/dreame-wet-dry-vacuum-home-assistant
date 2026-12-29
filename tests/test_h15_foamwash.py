"""H15 Pro FoamWash telemetry observed on w2515e (read-only profile)."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


def _foamwash(component):
    api = SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": True, "status": 4, "battery": 77}),
        get_status_props=AsyncMock(return_value={"2.1": 4, "6.7": 3563, "19.3": 3567}),
        set_property=AsyncMock(return_value=True),
    )
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "foam", {"model": "dreame.hold.w2515e"}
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
    assert len(_entities(component, coord, "binary_sensor")) == 2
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
