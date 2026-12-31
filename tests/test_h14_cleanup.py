"""Tests for the H14 Pro entity cleanup, time platform, selects, and migration."""
import asyncio
import importlib
import logging
import sys
import types
from datetime import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from custom_components.dreame_wet_dry_vacuum.const import (
    CONSUMABLE_MAX_KEYS,
    CONSUMABLE_SENSORS,
    H14_LIVE_KEYS,
    KNOWN_MQTT_PROPS,
    KNOWN_NUMBER_PROPS,
    KNOWN_SELECT_PROPS,
    KNOWN_SWITCH_PROPS,
    KNOWN_TIME_PROPS,
    decode_h14_dry_schedule,
)


def _make_h14_coordinator(component, model="dreame.hold.w2306e"):
    api = types.SimpleNamespace(
        get_properties=AsyncMock(return_value=[]),
        set_property=AsyncMock(return_value=True),
    )
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "test-device", {"did": "test-device", "model": model}
    )
    coordinator.data = coordinator._build_data()
    return coordinator


# ---------------------------------------------------------------------------
# Step 1, 2, 4, 5: Table contents
# ---------------------------------------------------------------------------


def test_h14_tables_removed_ghosts_and_added_new_controls():
    for removed in ((4, 5), (4, 6), (4, 7), (7, 7), (20, 3), (21, 7), (22, 7), (16, 3)):
        assert removed not in KNOWN_MQTT_PROPS

    # The rear brush stays in the shared table for the H15 Pro Heat; only the
    # H14 setup skips it.
    from custom_components.dreame_wet_dry_vacuum.const import H14_SKIPPED_CONSUMABLES

    assert [c["key"] for c in CONSUMABLE_SENSORS] == ["front_brush", "back_brush", "filter"]
    assert H14_SKIPPED_CONSUMABLES == {"back_brush"}
    assert CONSUMABLE_MAX_KEYS == ["6.6", "7.6", "19.2"]

    assert (16, 4) not in KNOWN_NUMBER_PROPS
    assert (1, 12) not in KNOWN_NUMBER_PROPS
    assert (1, 14) in KNOWN_NUMBER_PROPS

    assert (16, 3) in KNOWN_SWITCH_PROPS
    assert KNOWN_SWITCH_PROPS[(16, 3)]["key"] == "elec_water"
    assert KNOWN_SWITCH_PROPS[(16, 3)]["inverted"] is True
    assert KNOWN_SWITCH_PROPS[(16, 3)]["config"] is True

    assert (1, 12) in KNOWN_TIME_PROPS
    assert KNOWN_TIME_PROPS[(1, 12)]["key"] == "time_dry_time"
    assert KNOWN_TIME_PROPS[(1, 12)]["config"] is True

    assert (1, 8) in KNOWN_SELECT_PROPS
    assert KNOWN_SELECT_PROPS[(1, 8)]["key"] == "self_clean_mode"
    assert KNOWN_SELECT_PROPS[(1, 8)]["config"] is True

    assert (1, 10) in KNOWN_SELECT_PROPS
    assert KNOWN_SELECT_PROPS[(1, 10)]["key"] == "auto_dry_mode"
    assert KNOWN_SELECT_PROPS[(1, 10)]["config"] is True

    assert {(1, 8), (1, 10), (1, 12), (1, 13), (16, 3)} <= set(H14_LIVE_KEYS)
    assert (16, 4) not in H14_LIVE_KEYS


# ---------------------------------------------------------------------------
# Step 4a: Voice volume range
# ---------------------------------------------------------------------------


def test_h14_volume_number_is_three_stops_without_unit(component):
    coordinator = _make_h14_coordinator(component)
    vol = component["number"].DreameWetDryNumber(
        coordinator, (1, 14), KNOWN_NUMBER_PROPS[(1, 14)]
    )
    assert vol._attr_unique_id == "test-device_volume"
    assert vol._attr_native_min_value == 0
    assert vol._attr_native_max_value == 60
    assert vol._attr_native_step == 30
    assert getattr(vol, "_attr_native_unit_of_measurement", None) is None


# ---------------------------------------------------------------------------
# Step 4b: Electrolysis switch (inverted, config)
# ---------------------------------------------------------------------------


def test_h14_elec_water_switch_is_inverted_config(component):
    coordinator = _make_h14_coordinator(component)
    coordinator.async_set_prop = AsyncMock(return_value=True)
    sw = component["switch"].DreameWetDrySwitch(
        coordinator, (16, 3), KNOWN_SWITCH_PROPS[(16, 3)]
    )
    assert sw._attr_unique_id == "test-device_elec_water"
    assert sw._attr_entity_category == "config"

    coordinator.data = {"16.3": 0}
    assert sw.is_on is True
    coordinator.data = {"16.3": 1}
    assert sw.is_on is False

    asyncio.run(sw.async_turn_on())
    coordinator.async_set_prop.assert_awaited_with(16, 3, 0)
    asyncio.run(sw.async_turn_off())
    coordinator.async_set_prop.assert_awaited_with(16, 3, 1)


# ---------------------------------------------------------------------------
# Step 4c: Scheduled drying schedule decoder & time entity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, (False, [])),
        (10000000, (True, [])),
        (111110, (True, ["tuesday", "wednesday", "thursday", "friday", "saturday"])),
        (1000001, (True, ["monday", "sunday"])),
        (
            1111111,
            ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
        ),
        (None, (False, [])),
        ("x", (False, [])),
        (-1, (False, [])),
        (True, (False, [])),
        (False, (False, [])),
    ],
)
def test_decode_h14_dry_schedule(raw, expected):
    if isinstance(expected, list):
        expected = (True, expected)
    assert decode_h14_dry_schedule(raw) == expected


def test_h14_time_entity_read_write_and_attributes(component):
    coordinator = _make_h14_coordinator(component)
    coordinator.async_set_prop = AsyncMock(return_value=True)
    entry = types.SimpleNamespace(runtime_data=coordinator)

    entities = []
    asyncio.run(component["time"].async_setup_entry(None, entry, entities.extend))
    assert len(entities) == 1
    entity = entities[0]
    assert entity._attr_unique_id == "test-device_time_dry_time"
    assert entity._attr_translation_key == "time_dry_time"
    assert entity._attr_entity_category == "config"

    coordinator.data = {"1.12": 14400, "1.13": 111110}
    assert entity.native_value == time(4, 0)
    assert entity.extra_state_attributes == {
        "schedule_enabled": True,
        "schedule_days": ["tuesday", "wednesday", "thursday", "friday", "saturday"],
    }

    coordinator.data = {"1.12": 0, "1.13": 0}
    assert entity.native_value == time(0, 0)
    assert entity.extra_state_attributes == {
        "schedule_enabled": False,
        "schedule_days": [],
    }

    coordinator.data = {"1.12": 90000, "1.13": 10000000}
    assert entity.native_value is None
    assert entity.extra_state_attributes == {
        "schedule_enabled": True,
        "schedule_days": [],
    }

    for invalid in (-1, None, "bad", True):
        coordinator.data = {"1.12": invalid}
        assert entity.native_value is None

    asyncio.run(entity.async_set_value(time(4, 30)))
    coordinator.async_set_prop.assert_awaited_once_with(1, 12, 16200)


def test_time_platform_skips_h15_and_generic(component):
    for model in ("dreame.hold.w2449e", "dreame.hold.w9999x"):
        coordinator = _make_h14_coordinator(component, model=model)
        entry = types.SimpleNamespace(runtime_data=coordinator)
        entities = []
        asyncio.run(component["time"].async_setup_entry(None, entry, entities.extend))
        assert entities == [], model


# ---------------------------------------------------------------------------
# Step 5: Drying mode (1.10) and self-cleaning mode (1.8) selects
# ---------------------------------------------------------------------------


def test_h14_auto_dry_mode_select_aliases_and_writes(component):
    coordinator = _make_h14_coordinator(component)
    coordinator.async_set_prop = AsyncMock(return_value=True)
    sel = component["select"].DreameWetDrySelect(
        coordinator, (1, 10), KNOWN_SELECT_PROPS[(1, 10)]
    )
    assert sel._attr_unique_id == "test-device_auto_dry_mode"
    assert sel._attr_entity_category == "config"
    assert sel._attr_options == ["ultra_fast", "quiet"]

    for raw, expected in ((1, "ultra_fast"), (2, "quiet"), (3, "ultra_fast"), (99, None)):
        coordinator.data = {"1.10": raw}
        assert sel.current_option == expected

    asyncio.run(sel.async_select_option("quiet"))
    coordinator.async_set_prop.assert_awaited_with(1, 10, 2)
    asyncio.run(sel.async_select_option("ultra_fast"))
    coordinator.async_set_prop.assert_awaited_with(1, 10, 3)


def test_h14_self_clean_mode_select(component):
    coordinator = _make_h14_coordinator(component)
    coordinator.async_set_prop = AsyncMock(return_value=True)
    sel = component["select"].DreameWetDrySelect(
        coordinator, (1, 8), KNOWN_SELECT_PROPS[(1, 8)]
    )
    assert sel._attr_unique_id == "test-device_self_clean_mode"
    assert sel._attr_entity_category == "config"
    assert sel._attr_options == ["quick", "deep", "smart"]

    for raw, option in ((2, "quick"), (3, "deep"), (4, "smart")):
        coordinator.data = {"1.8": raw}
        assert sel.current_option == option
        asyncio.run(sel.async_select_option(option))
        coordinator.async_set_prop.assert_awaited_with(1, 8, raw)


# ---------------------------------------------------------------------------
# Step 1 & 2: Disabled-by-default sensors and MQTT ghost-property guard
# ---------------------------------------------------------------------------


def test_h14_sensors_disabled_by_default_flags(component):
    coordinator = _make_h14_coordinator(component)
    disabled_keys = {
        (1, 28), (1, 49), (6, 7), (19, 3), (4, 3),
        (1, 55), (1, 56), (1, 57), (1, 68), (1, 69),
    }
    enabled_keys = {(4, 1), (4, 2), (1, 64), (2, 1), (3, 1)}

    for key in disabled_keys:
        sensor = component["sensor"].DreameWetDrySensor(coordinator, key)
        assert sensor._attr_entity_registry_enabled_default is False, key

    for key in enabled_keys:
        sensor = component["sensor"].DreameWetDrySensor(coordinator, key)
        assert getattr(sensor, "_attr_entity_registry_enabled_default", True) is True, key


def test_h14_mqtt_update_with_removed_props_creates_no_entities(component):
    coordinator = _make_h14_coordinator(component)
    entry = types.SimpleNamespace(runtime_data=coordinator)
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, entry, sensors.extend))
    initial_count = len(sensors)

    coordinator._apply_mqtt_state({(4, 5): [60], (4, 6): 0, (4, 7): [3], (7, 7): 3400, (20, 3): 100})
    assert len(sensors) == initial_count
    created_keys = {
        s._key for s in sensors if isinstance(s, component["sensor"].DreameWetDrySensor)
    }
    assert not ({(4, 5), (4, 6), (4, 7), (7, 7), (20, 3)} & created_keys)


def test_rear_brush_consumable_only_skipped_on_the_h14(component):
    """The H14 has one roller; the H15 Pro Heat keeps its rear brush sensors."""
    consumable = component["sensor"].DreameWetDryConsumableSensor

    h14 = _make_h14_coordinator(component)
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, types.SimpleNamespace(runtime_data=h14), sensors.extend))
    assert {s._attr_translation_key for s in sensors if isinstance(s, consumable)} == {
        "consumable_front_brush", "consumable_filter",
    }

    h15 = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), types.SimpleNamespace(), "test-device", {"model": "dreame.hold.w2449e"}
    )
    h15.props[(7, 7)] = 3400
    h15.data = h15._build_data()
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, types.SimpleNamespace(runtime_data=h15), sensors.extend))
    keys = {s._attr_translation_key for s in sensors if isinstance(s, consumable)}
    assert {"consumable_back_brush", "consumable_back_brush_percent"} <= keys


@pytest.mark.parametrize("model", ["dreame.hold.w2449e", "dreame.hold.w2625l"])
@pytest.mark.parametrize(
    ("value", "created"),
    [(3400, True), ("3400", True), (0, True), (-1, False), ("-1", False), (-2, False), ("", False), ("x", False)],
)
def test_rear_brush_reported_after_the_setup_gets_its_sensors_once(component, model, value, created):
    """The first scan ends after the entities are created."""
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), types.SimpleNamespace(), "test-device", {"model": model}
    )
    coordinator.data = coordinator._build_data()
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, types.SimpleNamespace(runtime_data=coordinator), sensors.extend))

    def rear_brush():
        return sorted(s._attr_unique_id for s in sensors if "back_brush" in s._attr_unique_id)

    assert rear_brush() == []
    coordinator.new_prop_callback(coordinator._apply_h15_values({"7.7": value}))
    coordinator.new_prop_callback({(7, 7)})
    assert rear_brush() == ([
        "test-device_consumable_back_brush", "test-device_consumable_back_brush_percent",
    ] if created else [])


@pytest.mark.parametrize("model", ["dreame.hold.w2306e", "dreame.hold.w2506", "dreame.hold.w2449e"])
@pytest.mark.parametrize("raw", [-1, "-1"])
def test_unreported_consumable_life_is_unknown(component, model, raw):
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), types.SimpleNamespace(), "test-device", {"model": model}
    )
    coordinator.data = {"6.7": raw}
    meta = next(m for m in CONSUMABLE_SENSORS if m["key"] == "front_brush")
    sensor = component["sensor"].DreameWetDryConsumableSensor(coordinator, meta)
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}
    # Used up is a real value.
    coordinator.data = {"6.7": 0}
    assert sensor.native_value == 0


@pytest.mark.parametrize("raw", [10**15, 10**25, float("inf")])
def test_impossible_date_is_unknown(component, raw):
    coordinator = _make_h14_coordinator(component)
    coordinator.data = {"1.55": raw}
    assert component["sensor"].DreameWetDrySensor(coordinator, (1, 55)).native_value is None


# ---------------------------------------------------------------------------
# Step 6: H14 entity registry migration
# ---------------------------------------------------------------------------


def _run_h14_migration_setup(component, monkeypatch, *, model, entries, entry_data=None, module_name="h14_mig_test"):
    removed = []
    disabled = []

    def remove_entity(entity_id):
        removed.append(entity_id)
        entries[:] = [e for e in entries if e.entity_id != entity_id]

    def update_entity(entity_id, **kwargs):
        disabled.append((entity_id, kwargs["disabled_by"]))
        next(e for e in entries if e.entity_id == entity_id).disabled_by = kwargs["disabled_by"]

    registry = types.SimpleNamespace(
        async_remove=remove_entity,
        async_update_entity=update_entity,
    )
    adapter = types.ModuleType("homeassistant.helpers.entity_registry")
    adapter.async_get = lambda hass: registry
    adapter.async_entries_for_config_entry = lambda reg, entry_id: entries
    adapter.RegistryEntryDisabler = types.SimpleNamespace(INTEGRATION="integration", USER="user")
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "entity_registry", adapter, raising=False)
    client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    client.async_get_clientsession = lambda hass: None
    monkeypatch.setitem(sys.modules, client.__name__, client)

    source = Path(component["coordinator"].__file__).with_name("__init__.py")
    spec = importlib.util.spec_from_file_location(
        f"custom_components.dreame_wet_dry_vacuum.{module_name}",
        source,
        submodule_search_locations=None,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(return_value=[{"did": "dev1", "model": model}]),
        get_device_record=AsyncMock(),
    )
    monkeypatch.setattr(module, "DreameAPI", lambda **kwargs: api)

    real_cls = module.DreameWetDryCoordinator

    def fake_coordinator(hass, entry, api_obj, device_id, device_info, profile):
        coord = real_cls(hass, entry, api_obj, device_id, device_info, profile)
        coord.async_config_entry_first_refresh = AsyncMock()
        coord.start_polling = lambda: None
        coord.stop_polling = lambda: None
        coord.start_mqtt = lambda: None
        return coord

    monkeypatch.setattr(module, "DreameWetDryCoordinator", fake_coordinator)

    async def executor(func, *args):
        return func(*args)

    def update_entry(entry_obj, *, data=None, options=None):
        if data is not None:
            entry_obj.data = data
        if options is not None:
            entry_obj.options = options

    entry = types.SimpleNamespace(
        entry_id="entry-1",
        data={
            "username": "u",
            "password": "p",
            "country": "FR",
            "region": "eu",
            "device_id": "dev1",
            "_profile_schema": 1,
            "_vacuum_entity_removed": 1,
            **(entry_data or {}),
        },
        options={},
        async_on_unload=lambda unsub: None,
        add_update_listener=lambda fn: None,
    )
    hass = types.SimpleNamespace(
        config=types.SimpleNamespace(country="FR"),
        async_add_executor_job=executor,
        bus=types.SimpleNamespace(async_listen_once=lambda *a: None),
        config_entries=types.SimpleNamespace(
            async_update_entry=update_entry,
            async_forward_entry_setups=AsyncMock(),
        ),
    )

    return module, hass, entry, removed, disabled


@pytest.mark.parametrize("model", ["dreame.hold.w2306e", "dreame.hold.w2306f"])
def test_h14_layout_migration_removes_ghosts_disables_diagnostics_and_is_idempotent(
    component, monkeypatch, caplog, model
):
    entries = [
        # Removed sensors (9)
        *[
            types.SimpleNamespace(
                entity_id=f"sensor.rem_{suffix}",
                domain="sensor",
                unique_id=f"dev1_{suffix}",
                disabled_by=None,
            )
            for suffix in (
                "4.5", "4.6", "4.7", "7.7", "20.3", "21.7", "22.7",
                "consumable_back_brush", "16.3",
            )
        ],
        # Removed numbers (2)
        types.SimpleNamespace(entity_id="number.brush_speed", domain="number", unique_id="dev1_brush_speed", disabled_by=None),
        types.SimpleNamespace(entity_id="number.time_dry_value", domain="number", unique_id="dev1_time_dry_value", disabled_by=None),
        # New switch sharing concept with 16.3 — must NOT be removed
        types.SimpleNamespace(entity_id="switch.elec_water", domain="switch", unique_id="dev1_elec_water", disabled_by=None),
        # Wrong domain matching a removed suffix — must NOT be removed
        types.SimpleNamespace(entity_id="switch.not_a_sensor", domain="switch", unique_id="dev1_16.3", disabled_by=None),
        # Disabled diagnostics (10): 1.28 already disabled by user -> must keep USER
        types.SimpleNamespace(entity_id="sensor.work_mode", domain="sensor", unique_id="dev1_1.28", disabled_by="user"),
        *[
            types.SimpleNamespace(
                entity_id=f"sensor.dis_{suffix}",
                domain="sensor",
                unique_id=f"dev1_{suffix}",
                disabled_by=None,
            )
            for suffix in ("1.49", "6.7", "19.3", "4.3", "1.55", "1.56", "1.57", "1.68", "1.69")
        ],
        # Active entities kept untouched
        types.SimpleNamespace(entity_id="sensor.status", domain="sensor", unique_id="dev1_2.1", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.warn", domain="sensor", unique_id="dev1_4.1", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.error", domain="sensor", unique_id="dev1_4.2", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.last_dur", domain="sensor", unique_id="dev1_1.64", disabled_by=None),
    ]

    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component, monkeypatch, model=model, entries=entries, module_name="h14_mig_ok"
    )

    with caplog.at_level(logging.INFO):
        assert asyncio.run(module.async_setup_entry(hass, entry)) is True

    assert entry.data["_h14_layout_schema"] == 1
    assert set(removed) == {
        "sensor.rem_4.5", "sensor.rem_4.6", "sensor.rem_4.7", "sensor.rem_7.7",
        "sensor.rem_20.3", "sensor.rem_21.7", "sensor.rem_22.7",
        "sensor.rem_consumable_back_brush", "sensor.rem_16.3",
        "number.brush_speed", "number.time_dry_value",
    }
    assert set(disabled) == {
        (f"sensor.dis_{suffix}", "integration")
        for suffix in ("1.49", "6.7", "19.3", "4.3", "1.55", "1.56", "1.57", "1.68", "1.69")
    }
    assert "removed 11, disabled 9" in caplog.text

    by_id = {e.entity_id: e for e in entries}
    assert by_id["sensor.work_mode"].disabled_by == "user"
    assert by_id["switch.elec_water"].disabled_by is None
    assert by_id["switch.not_a_sensor"].disabled_by is None
    for kept in ("sensor.status", "sensor.warn", "sensor.error", "sensor.last_dur"):
        assert by_id[kept].disabled_by is None

    # User re-enables a diagnostic; a second setup must not disable it again.
    by_id["sensor.dis_1.49"].disabled_by = None
    removed.clear()
    disabled.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert disabled == []
    assert by_id["sensor.dis_1.49"].disabled_by is None


def test_h15_mapping_button_is_removed_once(component, monkeypatch):
    entries = [
        types.SimpleNamespace(entity_id="button.refresh_mapping_snapshot", domain="button", unique_id="dev1_h15_refresh_mapping", disabled_by=None),
        types.SimpleNamespace(entity_id="button.self_clean", domain="button", unique_id="dev1_h15_command_self_clean", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.mapping_changes", domain="sensor", unique_id="dev1_h15_mapping_changes", disabled_by="integration"),
    ]
    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component,
        monkeypatch,
        model="dreame.hold.w2449e",
        entries=entries,
        entry_data={"_h15_entity_schema": 2, "_h15_controls_schema": 2, "_h15_layout_schema": 2},
        module_name="h15_mapping_button",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    # The sensor that showed this button's result goes away too.
    assert removed == ["button.refresh_mapping_snapshot", "sensor.mapping_changes"]
    assert disabled == []
    assert entry.data["_h15_mapping_button_removed"] == 1
    assert {e.entity_id for e in entries} == {"button.self_clean"}

    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


def test_h14_entry_skips_h15_mapping_button_cleanup(component, monkeypatch):
    module, hass, entry, _removed, _disabled = _run_h14_migration_setup(
        component,
        monkeypatch,
        model="dreame.hold.w2306e",
        entries=[],
        entry_data={"_h14_layout_schema": 1},
        module_name="h14_no_mapping_button",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert "_h15_mapping_button_removed" not in entry.data


def _detergent_entries():
    return [
        types.SimpleNamespace(entity_id=entity_id, domain=domain, unique_id=unique_id, disabled_by=None)
        for entity_id, domain, unique_id in (
            ("select.ratio", "select", "dev1_h15_setting_1_67"),
            ("select.voice", "select", "dev1_h15_setting_1_17"),
            # Same unique ID in another domain, and another vacuum: never removed.
            ("switch.same_unique_id", "switch", "dev1_h15_setting_1_67"),
            ("select.other_vacuum", "select", "dev2_h15_setting_1_67"),
        )
    ]


_H15_FLAGS = {
    "_h15_entity_schema": 2, "_h15_controls_schema": 2, "_h15_layout_schema": 2,
    "_h15_mapping_button_removed": 1, "_h15_water_alert_merged": 1,
}


def test_w2449n_detergent_ratio_is_removed_once(component, monkeypatch):
    entries = _detergent_entries()
    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component, monkeypatch, model="dreame.hold.w2449n", entries=entries,
        entry_data=dict(_H15_FLAGS), module_name="w2449n_ratio",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == ["select.ratio"]
    assert disabled == []
    assert entry.data["_h15_detergent_ratio_removed"] == 1

    entries.append(_detergent_entries()[0])
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2449e", _H15_FLAGS),
        ("dreame.hold.w2449g", _H15_FLAGS),
        ("dreame.hold.w2306e", {"_h14_layout_schema": 1}),
        ("dreame.hold.w2515e", {}),
        ("dreame.hold.w2625l", {"_t16_entity_schema": 1}),
        ("dreame.hold.w2619e", {"_t16_entity_schema": 1}),
        ("dreame.hold.w9999x", {"_profile_schema": 1}),
    ],
)
def test_other_models_keep_the_detergent_ratio(component, monkeypatch, model, extra_data):
    module, hass, entry, removed, _disabled = _run_h14_migration_setup(
        component, monkeypatch, model=model, entries=_detergent_entries(),
        entry_data=dict(extra_data), module_name="ratio_kept",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_h15_detergent_ratio_removed" not in entry.data


def _mapping_entries(disabled_by="integration"):
    return [
        types.SimpleNamespace(entity_id=entity_id, domain=domain, unique_id=unique_id, disabled_by=disabled_by)
        for entity_id, domain, unique_id in (
            ("sensor.mapping_changes", "sensor", "dev1_h15_mapping_changes"),
            # Another sensor, domain or vacuum: never removed.
            ("sensor.last_clean", "sensor", "dev1_h15_last_session"),
            ("button.same_unique_id", "button", "dev1_h15_mapping_changes"),
            ("sensor.other_vacuum", "sensor", "dev2_h15_mapping_changes"),
        )
    ]


@pytest.mark.parametrize("disabled_by", ["integration", "user", None])
@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2449e", _H15_FLAGS),
        ("dreame.hold.w2449g", _H15_FLAGS),
        ("dreame.hold.w2449n", _H15_FLAGS),
        ("dreame.hold.w2625l", {"_t16_entity_schema": 1}),
        ("dreame.hold.w2619e", {"_t16_entity_schema": 1}),
    ],
)
def test_mapping_changes_sensor_is_removed_once(component, monkeypatch, model, extra_data, disabled_by):
    entries = _mapping_entries(disabled_by)
    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component, monkeypatch, model=model, entries=entries,
        entry_data=dict(extra_data), module_name="mapping_sensor",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == ["sensor.mapping_changes"]
    assert disabled == []
    assert entry.data["_mapping_sensor_removed"] == 1

    entries.append(_mapping_entries()[0])
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2306e", {"_h14_layout_schema": 1}),
        ("dreame.hold.w2318b", {}),
        ("dreame.hold.w2506", {}),
        ("dreame.hold.w2515e", {}),
        ("dreame.hold.w9999x", {"_profile_schema": 1}),
    ],
)
def test_other_models_skip_the_mapping_sensor_cleanup(component, monkeypatch, model, extra_data):
    module, hass, entry, removed, _disabled = _run_h14_migration_setup(
        component, monkeypatch, model=model, entries=_mapping_entries(),
        entry_data=dict(extra_data), module_name="mapping_sensor_kept",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_mapping_sensor_removed" not in entry.data


@pytest.mark.parametrize("model", ["dreame.hold.w2449e", "dreame.hold.w2625l", "dreame.hold.w2619e"])
def test_mapping_changes_sensor_is_not_created(component, model):
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), types.SimpleNamespace(), "test-device", {"model": model}
    )
    coordinator.data = coordinator._build_data()
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, types.SimpleNamespace(runtime_data=coordinator), sensors.extend))
    assert sensors
    assert not [s for s in sensors if s._attr_unique_id.endswith("mapping_changes")]


_WATER_ALERT_ENTRIES = (
    ("binary_sensor.clean_water_tank_empty", "binary_sensor", "dev1_h15_warn_0_1"),
    ("binary_sensor.clean_water_tank_empty_2", "binary_sensor", "dev1_h15_error_23_1"),
    # Same unique ID in another domain, and another vacuum: never removed.
    ("sensor.same_unique_id", "sensor", "dev1_h15_error_23_1"),
    ("binary_sensor.other_vacuum", "binary_sensor", "dev2_h15_error_23_1"),
)


def _water_alert_entries():
    return [
        types.SimpleNamespace(entity_id=entity_id, domain=domain, unique_id=unique_id, disabled_by=None)
        for entity_id, domain, unique_id in _WATER_ALERT_ENTRIES
    ]


@pytest.mark.parametrize("model", ["dreame.hold.w2449e", "dreame.hold.w2449g", "dreame.hold.w2449n"])
def test_h15_second_clean_water_alert_is_removed_once(component, monkeypatch, model):
    entries = _water_alert_entries()
    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component,
        monkeypatch,
        model=model,
        entries=entries,
        entry_data={
            "_h15_entity_schema": 2, "_h15_controls_schema": 2, "_h15_layout_schema": 2,
            "_h15_mapping_button_removed": 1,
        },
        module_name="h15_water_alert",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == ["binary_sensor.clean_water_tank_empty_2"]
    assert disabled == []
    assert entry.data["_h15_water_alert_merged"] == 1

    # The flag stops the cleanup from running again.
    entries.append(_water_alert_entries()[1])
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2306e", {"_h14_layout_schema": 1}),
        ("dreame.hold.w2318b", {}),
        ("dreame.hold.w2506", {}),
        ("dreame.hold.w2515e", {}),
        ("dreame.hold.w2625l", {"_t16_entity_schema": 1}),
        ("dreame.hold.w2619e", {"_t16_entity_schema": 1}),
        ("dreame.hold.w9999x", {"_profile_schema": 1}),
    ],
)
def test_other_models_skip_the_clean_water_alert_cleanup(component, monkeypatch, model, extra_data):
    module, hass, entry, removed, _disabled = _run_h14_migration_setup(
        component,
        monkeypatch,
        model=model,
        entries=_water_alert_entries(),
        entry_data=extra_data,
        module_name="no_water_alert_cleanup",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_h15_water_alert_merged" not in entry.data


@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2449e", {"_h15_entity_schema": 2, "_h15_controls_schema": 2, "_h15_layout_schema": 2}),
        ("dreame.hold.w9999x", {}),
    ],
)
def test_h14_layout_migration_does_not_touch_h15_or_generic(
    component, monkeypatch, model, extra_data
):
    entries = [
        types.SimpleNamespace(entity_id="sensor.s45", domain="sensor", unique_id="dev1_4.5", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.s128", domain="sensor", unique_id="dev1_1.28", disabled_by=None),
    ]
    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component,
        monkeypatch,
        model=model,
        entries=entries,
        entry_data=extra_data,
        module_name=f"h14_mig_skip_{model.replace('.', '_')}",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert disabled == []
    assert "_h14_layout_schema" not in entry.data


def _generic_sensor_entries():
    return [
        types.SimpleNamespace(entity_id=entity_id, domain=domain, unique_id=unique_id, disabled_by=None)
        for entity_id, domain, unique_id in (
            ("sensor.status", "sensor", "dev1_2.1"),
            ("sensor.battery", "sensor", "dev1_3.1"),
            # Another property, domain or vacuum: never removed.
            ("sensor.own_battery", "sensor", "dev1_h15_property_3_1"),
            ("binary_sensor.same_unique_id", "binary_sensor", "dev1_2.1"),
            ("sensor.other_vacuum", "sensor", "dev2_3.1"),
        )
    ]


@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2449e", {**_H15_FLAGS}),
        ("dreame.hold.w2449n", {**_H15_FLAGS, "_h15_detergent_ratio_removed": 1}),
        ("dreame.hold.w2625l", {"_t16_entity_schema": 1}),
        ("dreame.hold.w2619e", {"_t16_entity_schema": 1}),
    ],
)
def test_generic_sensors_are_removed_once_after_a_profile_change(component, monkeypatch, model, extra_data):
    entries = _generic_sensor_entries()
    module, hass, entry, removed, disabled = _run_h14_migration_setup(
        component, monkeypatch, model=model, entries=entries,
        entry_data=dict(extra_data), module_name="generic_sensors",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == ["sensor.status", "sensor.battery"]
    assert disabled == []

    # Only once, as long as the profile stays the same.
    entries.append(_generic_sensor_entries()[0])
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []

    # Generic profile: its sensors stay. Back to automatic: removed again.
    entry.options = {"profile": "generic"}
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_generic_sensors_removed" not in entry.data
    entry.options = {}
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == ["sensor.status"]


@pytest.mark.parametrize(
    ("model", "extra_data"),
    [
        ("dreame.hold.w2306e", {"_h14_layout_schema": 1}),
        ("dreame.hold.w2318e", {"_h14_layout_schema": 1}),
        ("dreame.hold.w2506", {}),
        ("dreame.hold.w2515e", {}),
        ("dreame.hold.w9999x", {"_profile_schema": 1}),
    ],
)
def test_other_models_keep_their_status_and_battery(component, monkeypatch, model, extra_data):
    module, hass, entry, removed, _disabled = _run_h14_migration_setup(
        component, monkeypatch, model=model, entries=_generic_sensor_entries(),
        entry_data=dict(extra_data), module_name="generic_sensors_kept",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_generic_sensors_removed" not in entry.data
