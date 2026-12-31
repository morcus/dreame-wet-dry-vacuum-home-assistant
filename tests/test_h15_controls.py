"""Exercise actual H15 entity/platform/coordinator methods without HA or cloud."""
import asyncio
import importlib
import sys
import types
from unittest.mock import AsyncMock

import pytest


@pytest.mark.parametrize("model,expected,layout_schema", [("dreame.hold.w2449e", ["sensor.old_setting", "sensor.raw_data"], 1), ("dreame.hold.w2449e", ["sensor.old_setting", "sensor.raw_data"], 0), ("dreame.hold.w2306e", [], 0)])
@pytest.mark.parametrize("discovery", ["list", "direct", "unresolved"])
def test_upgrade_only_disables_superseded_h15_setting_sensors(component, monkeypatch, model, expected, layout_schema, discovery):
    from pathlib import Path

    changed = []
    def update_entity(entity_id, **kwargs):
        changed.append(entity_id)
        next(e for e in entries if e.entity_id == entity_id).disabled_by = kwargs["disabled_by"]

    removed = []
    def remove_entity(entity_id):
        removed.append(entity_id)
        entries[:] = [entity for entity in entries if entity.entity_id != entity_id]

    registry = types.SimpleNamespace(async_update_entity=update_entity, async_remove=remove_entity)
    entries = [
        types.SimpleNamespace(entity_id="sensor.old_setting", domain="sensor", unique_id="test-device_h15_property_16_1", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.raw_data", domain="sensor", unique_id="test-device_h15_property_1_68", disabled_by=None),
        types.SimpleNamespace(entity_id="sensor.h14_status", domain="sensor", unique_id="test-device_2.1", disabled_by=None),
        types.SimpleNamespace(entity_id="vacuum.test_device", domain="vacuum", unique_id="test-device_vacuum", disabled_by=None),
        types.SimpleNamespace(entity_id="vacuum.other_device", domain="vacuum", unique_id="other-device_vacuum", disabled_by=None),
    ]
    adapter = types.ModuleType("homeassistant.helpers.entity_registry")
    adapter.async_get = lambda hass: registry
    adapter.async_entries_for_config_entry = lambda reg, entry_id: entries
    adapter.RegistryEntryDisabler = types.SimpleNamespace(INTEGRATION="integration")
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "entity_registry", adapter, raising=False)
    client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    client.async_get_clientsession = lambda hass: None
    monkeypatch.setitem(sys.modules, client.__name__, client)
    source = Path(component["coordinator"].__file__).with_name("__init__.py")
    spec = importlib.util.spec_from_file_location(
        "custom_components.dreame_wet_dry_vacuum.setup_validation", source,
        submodule_search_locations=None,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert all("vacuum" not in p.platforms for p in component["models"].PROFILES_BY_KEY.values())
    api = types.SimpleNamespace(
        login=AsyncMock(), get_devices=AsyncMock(return_value=[{"did": "test-device", "model": model}] if discovery == "list" else []),
        get_device_record=AsyncMock(return_value={"did": "test-device", "model": model}),
    )
    monkeypatch.setattr(module, "DreameAPI", lambda **kwargs: api)
    coordinator = make_coordinator(component, model)
    coordinator.async_config_entry_first_refresh = AsyncMock()
    coordinator.start_polling = lambda: None
    coordinator.start_mqtt = lambda: None
    monkeypatch.setattr(module, "DreameWetDryCoordinator", lambda *args: coordinator)
    entry = types.SimpleNamespace(entry_id="test-entry", data={
        "username": "user", "password": "pw", "country": "IL", "region": "auto",
        "device_id": "test-device", "_h15_entity_schema": 2, "_h15_layout_schema": layout_schema,
    }, options={})

    async def executor(func, *args):
        return func(*args)

    def update_entry(entry, *, data=None, options=None):
        if data is not None:
            entry.data = data
        if options is not None:
            entry.options = options

    hass = types.SimpleNamespace(
        config=types.SimpleNamespace(country="IL"), async_add_executor_job=executor,
        bus=types.SimpleNamespace(async_listen_once=lambda event, callback: stop_listeners.append((event, callback))),
        config_entries=types.SimpleNamespace(
            async_update_entry=update_entry,
            async_forward_entry_setups=AsyncMock(),
        ),
    )
    stop_listeners = []
    entry.async_on_unload = lambda unsub: None
    entry.add_update_listener = lambda fn: None
    if discovery == "unresolved":
        from custom_components.dreame_wet_dry_vacuum.api import DreameAPIError
        api.get_device_record.side_effect = DreameAPIError("Device unavailable")
        with pytest.raises(module.ConfigEntryNotReady):
            asyncio.run(module.async_setup_entry(hass, entry))
        assert changed == []
        coordinator.async_config_entry_first_refresh.assert_not_awaited()
        return
    assert asyncio.run(module.async_setup_entry(hass, entry))
    if discovery == "direct":
        api.get_device_record.assert_awaited_once_with("test-device", [])
    else:
        api.get_device_record.assert_not_awaited()
    assert changed == expected
    # The status sensor of another profile only goes from the Pro Heat models.
    cleaned = ["vacuum.test_device"] + (["sensor.h14_status"] if expected else [])
    assert removed == cleaned
    assert any(entity.entity_id == "vacuum.other_device" for entity in entries)
    assert entry.data["_vacuum_entity_removed"] == 1
    if expected:
        # A user's later decision to re-enable a diagnostic is respected.
        assert asyncio.run(module.async_setup_entry(hass, entry))
        assert changed == expected
        assert removed == cleaned


def make_coordinator(component, model="dreame.hold.w2449e"):
    api = types.SimpleNamespace(
        get_properties=AsyncMock(return_value=[]),
        set_h15_properties=AsyncMock(return_value=True),
    )
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "test-device", {"model": model}
    )
    coordinator.props.update({(16, 6): 1, (16, 1): 2, (16, 2): 2, (16, 7): 4, (16, 8): 0, (24, 1): 2})
    coordinator.data = coordinator._build_data()
    return coordinator


def test_platforms_create_proper_h15_entities_and_keep_h14_controls(component):
    from custom_components.dreame_wet_dry_vacuum.const import (
        KNOWN_NUMBER_PROPS,
        KNOWN_SELECT_PROPS,
        KNOWN_SWITCH_PROPS,
    )
    for model, sizes in [
        ("dreame.hold.w2449e", (11, 17, 2)),
        ("dreame.hold.w2306e", (len(KNOWN_SELECT_PROPS), len(KNOWN_SWITCH_PROPS), len(KNOWN_NUMBER_PROPS))),
    ]:
        coordinator = make_coordinator(component, model)
        entry = types.SimpleNamespace(runtime_data=coordinator)
        for platform, size in zip(("select", "switch", "number"), sizes, strict=True):
            entities = []
            asyncio.run(component[platform].async_setup_entry(None, entry, entities.extend))
            assert len(entities) == size
            assert all((e._attr_unique_id.startswith("test-device_h15_setting_")) == coordinator.is_h15_pro_heat for e in entities)


def test_h15_switch_polarity_and_invalid_select_are_handled(component):
    coordinator = make_coordinator(component)
    coordinator.props[(1, 9)] = 0
    coordinator.data = coordinator._build_data()
    controls = types.SimpleNamespace(**{name: getattr(component[platform], name) for platform, name in [("select", "DreameH15Select"), ("switch", "DreameH15Switch"), ("number", "DreameH15Number")]})
    switch = controls.DreameH15Switch(coordinator, (1, 9))
    assert switch.is_on is True
    asyncio.run(switch.async_turn_off())
    assert switch.is_on is False
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 9): 1}
    select = controls.DreameH15Select(coordinator, (23, 1))
    with pytest.raises(component["error"]):
        asyncio.run(select.async_select_option("Unknown"))
    assert coordinator.api.set_h15_properties.call_count == 1


def test_rejected_batch_keeps_local_setting_values(component):
    coordinator = make_coordinator(component)
    coordinator.api.set_h15_properties.return_value = False
    before = dict(coordinator.props)
    select = component["select"].DreameH15Select(coordinator, (16, 7))
    with pytest.raises(component["error"]):
        asyncio.run(select.async_select_option("Turbo Mode"))
    assert coordinator.props == before
    assert select.current_option == "Personalized Mode"


def test_suction_unavailable_while_hot_and_arm_unavailable_if_unknown(component):
    coordinator = make_coordinator(component)
    controls = types.SimpleNamespace(**{name: getattr(component[platform], name) for platform, name in [("select", "DreameH15Select"), ("switch", "DreameH15Switch"), ("number", "DreameH15Number")]})
    suction = controls.DreameH15Select(coordinator, (16, 1))
    assert suction.available
    coordinator.data["16.8"] = 1
    assert not suction.available
    arm = controls.DreameH15Switch(coordinator, (24, 1), arm_bit=0)
    coordinator.data.pop("24.1")
    assert not arm.available
    assert arm.is_on is None


def test_suction_works_when_the_unit_never_reports_hot_water(component):
    coordinator = make_coordinator(component)
    del coordinator.props[(16, 8)]
    coordinator.data = coordinator._build_data()
    suction = component["select"].DreameH15Select(coordinator, (16, 1))
    hot_water = component["select"].DreameH15Select(coordinator, (16, 8))
    assert suction.available
    asyncio.run(coordinator.async_set_h15_setting((16, 1), 3))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {
        (16, 1): 3, (16, 2): 2, (16, 7): 4, (16, 6): 1,
    }
    # The mode itself stays unknown: no value is made up for it.
    assert (16, 8) not in coordinator.props
    assert hot_water.current_option is None


def test_live_hot_water_answer_still_blocks_suction(component):
    coordinator = make_coordinator(component)
    del coordinator.props[(16, 8)]
    coordinator.api.get_properties.return_value = [
        {"siid": 16, "piid": 8, "code": 0, "value": 1}
    ]
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_set_h15_setting((16, 1), 3))
    coordinator.api.set_h15_properties.assert_not_called()


def test_concurrent_arm_switches_preserve_each_other(component):
    coordinator = make_coordinator(component)
    calls = []

    async def acknowledge(did, plan):
        calls.append(dict(plan))
        await asyncio.sleep(0)
        return True

    coordinator.api.set_h15_properties.side_effect = acknowledge

    async def write_both():
        await asyncio.gather(
            coordinator.async_set_h15_setting((24, 1), 0, arm_bit=0),
            coordinator.async_set_h15_setting((24, 1), 0, arm_bit=3),
        )

    asyncio.run(write_both())
    assert calls == [{(24, 1): 3}, {(24, 1): 11}]
    assert coordinator.props[(24, 1)] == 11


def test_h15_write_path_rejects_h14_device(component):
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_set_h15_setting((23, 1), 0))
    coordinator.api.set_h15_properties.assert_not_called()


def test_raw_setting_sensors_are_optional_diagnostics_only_on_h15(component):
    coordinator = make_coordinator(component)
    h15 = component["sensor"].DreameH15PropertySensor(coordinator, (16, 1))
    assert h15._attr_entity_registry_enabled_default is False
    assert h15._attr_entity_category == "diagnostic"
    battery = component["sensor"].DreameH15PropertySensor(coordinator, (3, 1))
    assert getattr(battery, "_attr_entity_registry_enabled_default", True)
    legacy = component["sensor"].DreameWetDrySensor(
        make_coordinator(component, "dreame.hold.w2306e"), (2, 1)
    )
    assert getattr(legacy, "_attr_entity_registry_enabled_default", True)


def test_reset_waits_for_real_counter_readback(component):
    coordinator = make_coordinator(component)
    coordinator.props[(19, 3)] = 3473
    coordinator.data = coordinator._build_data()
    asyncio.run(coordinator.async_send_h15_command('reset_filter'))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(19, 1): 1}
    assert coordinator.data['19.3'] == 3473
    assert (19, 1) not in coordinator.props
    coordinator.api.get_properties.side_effect = [[], [{'siid': 19, 'piid': 3, 'code': 0, 'value': 3600}]]
    asyncio.run(coordinator.async_send_h15_command('reset_filter'))
    assert coordinator.data['19.3'] == 3600


def test_rejected_command_does_not_change_sensor_state(component):
    coordinator = make_coordinator(component)
    coordinator.props[(6, 7)] = 3413
    coordinator.api.set_h15_properties.return_value = False
    with pytest.raises(component['error']):
        asyncio.run(coordinator.async_send_h15_command('reset_front_brush'))
    assert coordinator.props[(6, 7)] == 3413


def test_h14_rejects_new_command_path(component):
    coordinator = make_coordinator(component, 'dreame.hold.w2306e')
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_send_h15_command('reset_filter'))
    coordinator.api.set_h15_properties.assert_not_called()


def test_actual_buttons_and_h14_button_platform(component):
    coordinator = make_coordinator(component)
    coordinator.props.update({(1, 28): 7, (1, 8): 4, (1, 10): 3, (3, 1): 100, (6, 7): 3413, (19, 3): 3473, (7, 7): -1})
    entry = types.SimpleNamespace(runtime_data=coordinator)
    buttons = []
    asyncio.run(component['button'].async_setup_entry(None, entry, buttons.extend))
    commands = {b._command: b for b in buttons if hasattr(b, '_command')}
    assert commands['start_self_clean'].available
    assert commands['start_self_dry'].available
    assert not commands['stop_self_clean'].available
    assert not commands['reset_back_brush'].available
    asyncio.run(commands['start_self_dry'].async_press())
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 2): 4}
    entry.runtime_data = make_coordinator(component, 'dreame.hold.w2306e')
    buttons = []
    asyncio.run(component['button'].async_setup_entry(None, entry, buttons.extend))
    assert len(buttons) == 2
    assert all(type(b).__name__ == 'DreameWetDryButton' for b in buttons)


def test_actual_alerts_do_not_mislabel_brush_missing_as_blocked(component):
    from custom_components.dreame_wet_dry_vacuum.const import H15_ALERT_BINARY_SENSORS
    coordinator = make_coordinator(component)
    alerts = [component['binary_sensor'].DreameWetDryMappedAlert(coordinator, meta) for meta in H15_ALERT_BINARY_SENSORS]
    blocked = next(a for a in alerts if a._attr_name == 'Roller brush blocked')
    missing = next(a for a in alerts if a._attr_name == 'Roller brush missing')
    coordinator.data['4.2'] = 16
    assert missing.is_on is True
    assert blocked.is_on is False
    coordinator.data['4.2'] = 23 << 4
    assert blocked.is_on is True
    assert missing.is_on is False
    coordinator.data['4.2'] = -1
    assert blocked.is_on is None


def test_schedule_slider_uses_minutes_but_writes_seconds(component):
    coordinator = make_coordinator(component)
    coordinator.props.update({(1, 76): 7200, (1, 77): 11111})
    coordinator.data = coordinator._build_data()
    number = component['number'].DreameH15Number(coordinator, (1, 76))
    assert number.native_value == 120
    assert number.extra_state_attributes['time'] == '02:00'
    asyncio.run(number.async_set_native_value(90))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 76): 5400, (1, 77): 11111}


def test_movement_always_sends_stop_after_start_rejection(component):
    coordinator = make_coordinator(component)
    coordinator.props[(10, 1)] = 2
    coordinator.snapshot['online'] = True
    coordinator.api.set_h15_properties.side_effect = [False, True]
    with pytest.raises(component['error']):
        asyncio.run(coordinator.async_send_h15_command('move_forward'))
    assert [call.args[1] for call in coordinator.api.set_h15_properties.call_args_list] == [{(100, 1): 1}, {(100, 1): 0}]


def test_cancelled_movement_still_stops_device(component, monkeypatch):
    coordinator = make_coordinator(component)
    coordinator.props[(10, 1)] = 2
    coordinator.snapshot['online'] = True
    async def cancel(_seconds):
        raise asyncio.CancelledError
    monkeypatch.setattr(component['coordinator'].asyncio, 'sleep', cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(coordinator.async_send_h15_command('move_backward'))
    assert [call.args[1] for call in coordinator.api.set_h15_properties.call_args_list] == [{(100, 2): 1}, {(100, 2): 0}]


def test_sleeping_snapshot_does_not_infer_tank_removal(component):
    coordinator = make_coordinator(component)
    coordinator.data.update({'1.28': 7, '4.1': 0, '4.2': 0, '4.83': -1})
    from custom_components.dreame_wet_dry_vacuum.const import H15_ALERT_BINARY_SENSORS
    for meta in H15_ALERT_BINARY_SENSORS:
        alert = component['binary_sensor'].DreameWetDryMappedAlert(coordinator, meta)
        assert alert.is_on is False
    raw = component['sensor'].DreameH15PropertySensor(coordinator, (4, 83))
    assert raw.native_value == -1
    assert raw.extra_state_attributes['mapping_status'] == 'unmapped'


def test_arm_mode_dropdown_reads_and_writes_without_losing_reserved_bit(component):
    coordinator = make_coordinator(component)
    dropdown = component['select'].DreameH15Select(coordinator, (24, 1))
    assert dropdown.current_option == 'All modes'
    assert len(dropdown.options) == 16
    asyncio.run(dropdown.async_select_option('None'))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(24, 1): 31}
    assert dropdown.current_option == 'None'


def test_uploaded_dirty_tank_full_state_is_confirmed_and_not_percent(component):
    from custom_components.dreame_wet_dry_vacuum.const import H15_ALERT_BINARY_SENSORS
    coordinator = make_coordinator(component)
    coordinator.data.update({'4.2': 4096, '4.6': 81})
    meta = next(meta for meta in H15_ALERT_BINARY_SENSORS if meta['name'] == 'Dirty water tank full')
    alert = component['binary_sensor'].DreameWetDryMappedAlert(coordinator, meta)
    assert alert.is_on is True
    assert alert.extra_state_attributes['mapping_status'] == 'confirmed'
    raw = component['sensor'].DreameH15PropertySensor(coordinator, (4, 6))
    assert raw.native_value == 'Full'
    assert raw.extra_state_attributes['mapping_status'] == 'confirmed'
    assert raw.extra_state_attributes['known_values'] == {'0': 'Normal', '81': 'Full'}
    assert '_attr_native_unit_of_measurement' not in raw.__dict__


def test_uploaded_dirty_tank_normal_state_is_confirmed_without_inventing_other_values(component):
    coordinator = make_coordinator(component)
    coordinator.data.update({'4.2': 0, '4.6': 0})
    raw = component['sensor'].DreameH15PropertySensor(coordinator, (4, 6))
    assert raw.native_value == 'Normal'
    assert raw.extra_state_attributes['mapping_status'] == 'confirmed'
    coordinator.data['4.6'] = 82
    assert raw.native_value == 'Unknown (82)'


@pytest.mark.parametrize("position,raw,label", [(0, 0, "Silent"), (1, 30, "Low"), (2, 60, "High")])
def test_three_position_volume_slider_sends_app_values(component, position, raw, label):
    coordinator = make_coordinator(component)
    slider = component["number"].DreameH15Number(coordinator, (1, 14))
    assert (slider._attr_native_min_value, slider._attr_native_max_value, slider._attr_native_step) == (0, 2, 1)
    assert slider._attr_mode == "slider"
    asyncio.run(slider.async_set_native_value(position))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 14): raw}
    assert slider.native_value == position
    assert slider.extra_state_attributes["volume_level"] == label


def test_volume_slider_rejects_invalid_or_unacknowledged_values(component):
    coordinator = make_coordinator(component)
    coordinator.props[(1, 14)] = 30
    coordinator.data = coordinator._build_data()
    slider = component["number"].DreameH15Number(coordinator, (1, 14))
    for value in (-1, 0.5, 3, float("nan")):
        with pytest.raises(component["error"]):
            asyncio.run(slider.async_set_native_value(value))
    coordinator.api.set_h15_properties.assert_not_called()
    coordinator.api.set_h15_properties.return_value = False
    with pytest.raises(component["error"]):
        asyncio.run(slider.async_set_native_value(2))
    assert slider.native_value == 1
    # Unsupported returned values remain unknown instead of rounding to a level.
    coordinator.data["1.14"] = 45
    assert slider.native_value is None


def test_h15_native_device_cards_and_h14_presentation(component):
    from custom_components.dreame_wet_dry_vacuum.const import (
        H15_ALERT_BINARY_SENSORS,
        H15_BUTTON_COMMANDS,
    )
    coordinator = make_coordinator(component)
    for platform in ("select", "switch", "number", "button"):
        entities = []
        asyncio.run(component[platform].async_setup_entry(None, types.SimpleNamespace(runtime_data=coordinator), lambda items, target=entities: target.extend(items)))
        assert all(getattr(e, "_attr_entity_category", None) != "config" for e in entities)
    for key in ((3, 1), (1, 28), (1, 29), (1, 53)):
        entity = component["sensor"].DreameH15PropertySensor(coordinator, key)
        assert entity._attr_entity_category is None
    for key in ((6, 7), (19, 3), (4, 2)):
        entity = component["sensor"].DreameH15PropertySensor(coordinator, key)
        assert entity._attr_entity_category == "diagnostic"
        assert getattr(entity, "_attr_entity_registry_enabled_default", True)
    raw = component["sensor"].DreameH15PropertySensor(coordinator, (1, 68))
    assert raw._attr_entity_registry_enabled_default is False
    for meta in H15_ALERT_BINARY_SENSORS:
        assert component["binary_sensor"].DreameWetDryMappedAlert(coordinator, meta)._attr_entity_category == "diagnostic"
    for command, meta in H15_BUTTON_COMMANDS.items():
        entity = component["button"].DreameWetDryCommandButton(coordinator, command, meta)
        assert getattr(entity, "_attr_entity_category", None) == ("diagnostic" if "reset" in meta else None)
    from custom_components.dreame_wet_dry_vacuum.const import CONSUMABLE_SENSORS
    for model, expected in (("dreame.hold.w2449e", "diagnostic"), ("dreame.hold.w2306e", None)):
        entity = component["sensor"].DreameWetDryConsumableSensor(make_coordinator(component, model), CONSUMABLE_SENSORS[0])
        assert getattr(entity, "_attr_entity_category", None) == expected


@pytest.mark.parametrize("system_country,manual", [("IL", False), ("il", False), (None, True), ("", True)])
def test_country_field_only_needed_without_system_country(config_flow_module, system_country, manual):
    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.hass = types.SimpleNamespace(config=types.SimpleNamespace(country=system_country))
    result = asyncio.run(flow.async_step_user())
    assert ("country" in result["data_schema"].schema) is manual


@pytest.mark.parametrize("system_country,user_country,expected", [("il", None, "IL"), (None, "DE", "DE")])
def test_setup_uses_automatic_country_without_changing_entry_configuration(config_flow_module, system_country, user_country, expected):
    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.hass = types.SimpleNamespace(config=types.SimpleNamespace(country=system_country))
    api = types.SimpleNamespace(login=AsyncMock(), get_devices=AsyncMock(return_value=[{"did": "device", "model": "dreame.hold.w2449e"}]))
    seen = []
    flow._api = lambda username, password, region, country: seen.append((region, country)) or api
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = lambda: None
    flow._async_abort_entries_match = lambda data: None
    data = {"username": "user", "password": "pw", "region": "auto"}
    if user_country:
        data["country"] = user_country
    result = asyncio.run(flow.async_step_user(data))
    assert seen == [("auto", expected)]
    assert result["data"]["country"] == expected
    assert result["data"]["region"] == "auto"
    assert result["data"]["username"] == "user"
    assert result["data"]["device_id"] == "device"
    api.login.assert_awaited_once()


def test_reauth_preserves_existing_account_country_and_manual_server(config_flow_module):
    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.hass = types.SimpleNamespace(config=types.SimpleNamespace(country="IL"))
    entry = types.SimpleNamespace(data={"username": "user", "country": "DE", "region": "eu"})
    flow._get_reauth_entry = lambda: entry
    seen = []
    flow._api = lambda username, password, region, country: seen.append((region, country)) or types.SimpleNamespace(login=AsyncMock())
    flow.async_update_reload_and_abort = lambda entry, data_updates: data_updates
    assert asyncio.run(flow.async_step_reauth_confirm({"password": "new-password"})) == {"password": "new-password"}
    assert seen == [("eu", "DE")]


@pytest.mark.parametrize("remaining,expected", [(3413, 94), (3473, 96), (3600, 100), (360, 10), (0, 0), (-1, None)])
def test_h15_consumables_use_app_percentage_and_preserve_minutes(component, remaining, expected):
    from custom_components.dreame_wet_dry_vacuum.const import CONSUMABLE_SENSORS
    coordinator = make_coordinator(component)
    for meta in CONSUMABLE_SENSORS:
        coordinator.data.update({meta["left"]: remaining, meta["max"]: 3600})
        entity = component["sensor"].DreameWetDryConsumableSensor(coordinator, meta, percentage=True)
        assert entity._attr_native_unit_of_measurement == "%"
        assert entity.native_value == expected
        if expected is not None:
            assert entity.extra_state_attributes["minutes_remaining"] == remaining
            assert entity.extra_state_attributes["full_life_source"] == "device"


def test_consumable_missing_maximum_is_unknown_on_h15_and_unchanged_on_h14(component):
    from custom_components.dreame_wet_dry_vacuum.const import CONSUMABLE_SENSORS
    meta = CONSUMABLE_SENSORS[0]
    # H15: a missing device maximum falls back to the app's 60-hour roller-brush life.
    for model, unit, value in (("dreame.hold.w2449e", "%", 94), ("dreame.hold.w2306e", "h", 56.9)):
        coordinator = make_coordinator(component, model)
        coordinator.data.update({"6.7": 3413, "6.6": -1})
        entity = component["sensor"].DreameWetDryConsumableSensor(coordinator, meta, percentage=True)
        assert entity._attr_native_unit_of_measurement == unit
        assert entity.native_value == value
        if model == "dreame.hold.w2449e":
            assert entity.extra_state_attributes["full_life_source"] == "default (60 h)"
        else:
            assert entity.extra_state_attributes["percent_remaining"] == 95


def test_h15_research_fields_stay_in_export_without_creating_sensor_entities(component):
    from custom_components.dreame_wet_dry_vacuum.const import (
        H15_GENERAL_SENSOR_KEYS,
        H15_MAINTENANCE_SENSOR_KEYS,
    )
    coordinator = make_coordinator(component)
    coordinator.props.update({(3, 1): 100, (1, 28): 7, (1, 68): 1, (4, 5): [81], (4, 6): 0, (4, 2): 0, (6, 7): 3413, (7, 7): -1})
    coordinator.data = coordinator._build_data()
    entities = []
    asyncio.run(component["sensor"].async_setup_entry(None, types.SimpleNamespace(runtime_data=coordinator), entities.extend))
    properties = [e._key for e in entities if isinstance(e, component["sensor"].DreameH15PropertySensor)]
    assert set(properties) <= H15_GENERAL_SENSOR_KEYS | H15_MAINTENANCE_SENSOR_KEYS
    assert (4, 6) in properties
    assert (1, 68) not in properties and (4, 5) not in properties and (7, 7) not in properties
    assert coordinator.props[(4, 5)] == [81]
    count_before = len(entities)
    coordinator.props[(16, 1)] = 3
    coordinator.new_prop_callback({(16, 1)})
    assert len(entities) == count_before  # Research callback does not add a duplicate control sensor.
    coordinator.props[(1, 54)] = 44
    count_before = len(entities)
    coordinator.new_prop_callback({(1, 54)})
    assert len(entities) == count_before + 1


def test_native_h15_settings_follow_custom_and_hot_water_context(component):
    coordinator = make_coordinator(component)
    suction = component["select"].DreameH15Select(coordinator, (16, 1))
    water = component["select"].DreameH15Select(coordinator, (16, 2))
    mode = component["select"].DreameH15Select(coordinator, (16, 7))
    coordinator.data.update({"16.6": 0, "16.7": 4, "16.8": 0})
    assert not suction.available and not water.available and not mode.available
    coordinator.data["16.6"] = 1
    assert suction.available and water.available and mode.available
    coordinator.data["16.7"] = 1
    assert not suction.available and not water.available and mode.available
    coordinator.data.update({"16.7": 4, "16.8": 1})
    assert not suction.available and water.available


def test_wash_dry_change_refreshes_companion_and_sends_complete_app_batch(component):
    coordinator = make_coordinator(component)
    coordinator.props.update({(1, 8): 2, (1, 10): 1})
    coordinator.api.get_properties.return_value = [{"siid": 1, "piid": 10, "code": 0, "value": 3}]
    asyncio.run(coordinator.async_set_h15_setting((1, 8), 4))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {
        (1, 8): 4, (1, 10): 3, (1, 81): 4, (1, 82): 3, (1, 75): 4, (1, 83): 3,
    }
    assert coordinator.data["1.10"] == 3


def test_missing_wash_companion_prevents_partial_batch(component):
    coordinator = make_coordinator(component)
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_set_h15_setting((1, 10), 3))
    coordinator.api.set_h15_properties.assert_not_called()


def test_awake_refresh_reads_app_only_settings_once_per_window(component, monkeypatch):
    """An MQTT push (unit online) triggers a throttled, read-only live read."""
    coordinator = make_coordinator(component)
    coordinator.props[(1, 28)] = 1  # awake (not "Sleeping"=7)
    coordinator.api.get_properties = AsyncMock(return_value=[
        {"siid": 1, "piid": 8, "code": 0, "value": 2},
        {"siid": 19, "piid": 2, "code": 0, "value": 3600},
        {"siid": 23, "piid": 1, "code": -704002000, "value": None},
    ])
    coordinator.api.set_h15_properties = AsyncMock()
    scheduled = []

    class _Done:
        def done(self):
            return True

    coordinator.hass = types.SimpleNamespace(
        async_create_background_task=lambda coro, name: scheduled.append(coro) or _Done()
    )
    coordinator.async_set_updated_data = lambda data: None
    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", AsyncMock())

    coordinator._apply_mqtt_state({(3, 1): 90})
    coordinator._apply_mqtt_state({(3, 1): 89})  # throttled: same window
    assert len(scheduled) == 1
    asyncio.run(scheduled[0])

    assert coordinator.props[(1, 8)] == 2
    assert coordinator.props[(19, 2)] == 3600
    assert (23, 1) not in coordinator.props  # failed reads are never invented
    coordinator.api.set_h15_properties.assert_not_called()


def test_awake_refresh_failure_is_non_fatal(component, monkeypatch):
    coordinator = make_coordinator(component)
    coordinator.api.get_properties = AsyncMock(side_effect=RuntimeError("offline"))
    scheduled = []
    coordinator.hass = types.SimpleNamespace(
        async_create_background_task=lambda coro, name: scheduled.append(coro) or None
    )
    coordinator.async_set_updated_data = lambda data: None
    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", AsyncMock())
    coordinator._apply_mqtt_state({(3, 1): 90})
    asyncio.run(scheduled[0])  # must not raise


def test_settings_cache_restores_app_settings_but_never_the_arm_bitfield(component):
    coordinator = make_coordinator(component)
    coordinator.props.clear()
    coordinator.props[(1, 8)] = 3  # live value wins over the cache

    class Cache:
        async def async_load(self):
            return {"values": {"26.1": 0, "1.8": 2, "24.1": 5, "3.1": 50}}

        def async_delay_save(self, *args, **kwargs):
            pass

    coordinator._h15_settings_store = Cache()
    asyncio.run(coordinator._async_restore_h15_settings())
    assert coordinator.props[(26, 1)] == 0
    assert coordinator.props[(1, 8)] == 3
    assert (24, 1) not in coordinator.props  # bit-merged writes must not use a stale base
    assert (3, 1) not in coordinator.props  # telemetry is never cached
    # Smart Moisture Protection: the app treats an unreported value as on (0).
    assert coordinator.props[(26, 2)] == 0
    assert (26, 2) in coordinator.h15_app_defaults
    coordinator._apply_h15_values({"26.2": 1})
    assert (26, 2) not in coordinator.h15_app_defaults


def test_cleaning_record_sums_dirt_levels_and_sessions(component):
    coordinator = make_coordinator(component)
    coordinator.hass = types.SimpleNamespace(config=types.SimpleNamespace(time_zone="UTC"))
    from datetime import UTC, datetime
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    rows = {64: [{"day": f"{today} 00:00:00/{today} 23:59:59", "data": "240"}],
            65: [{"day": f"{today} 00:00:00/{today} 23:59:59", "data": "90"}],
            66: [{"day": f"{today} 00:00:00/{today} 23:59:59", "data": "0"}]}
    coordinator.api.get_clean_statistics = AsyncMock(side_effect=lambda did, piid, *a: rows[piid])
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    coordinator.api.get_clean_sessions = AsyncMock(return_value=[
        {"eventTime": now_ms, "valueStr": '[{"piid":189,"value":60},{"piid":190,"value":12},{"piid":7,"value":999}]'},
    ])
    coordinator.api.check_device_version = AsyncMock(return_value={"curVersion": "2.1.8_1047", "hasNewFirmware": False})
    coordinator.async_set_updated_data = lambda data: None
    asyncio.run(coordinator._async_refresh_h15_extras())
    stats = coordinator.h15_clean_stats
    assert stats["today"] == {"light": 240, "moderate": 90, "heavy": 0}
    assert stats["sessions"][0]["seconds"] == 72
    assert stats["sessions_week"] == 1
    assert coordinator.h15_firmware["curVersion"] == "2.1.8_1047"


@pytest.mark.parametrize(
    ("stored", "expected_region"),
    [({"region": "eu"}, "eu"), ({"region": "cn"}, "cn"), ({}, "eu")],
)
def test_legacy_entry_keeps_de_login_country_and_region(component, monkeypatch, stored, expected_region):
    """Entries created before country support keep logging in exactly as before."""
    from pathlib import Path

    registry = types.SimpleNamespace(async_update_entity=lambda *a, **k: None, async_remove=lambda *a: None)
    adapter = types.ModuleType("homeassistant.helpers.entity_registry")
    adapter.async_get = lambda hass: registry
    adapter.async_entries_for_config_entry = lambda reg, entry_id: []
    adapter.RegistryEntryDisabler = types.SimpleNamespace(INTEGRATION="integration")
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "entity_registry", adapter, raising=False)
    client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    client.async_get_clientsession = lambda hass: None
    monkeypatch.setitem(sys.modules, client.__name__, client)
    source = Path(component["coordinator"].__file__).with_name("__init__.py")
    spec = importlib.util.spec_from_file_location(
        "custom_components.dreame_wet_dry_vacuum.legacy_setup_validation", source,
        submodule_search_locations=None,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    api_kwargs = {}
    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(return_value=[{"did": "test-device", "model": "dreame.hold.w2306e"}]),
        get_device_record=AsyncMock(),
    )

    def make_api(**kwargs):
        api_kwargs.update(kwargs)
        return api

    monkeypatch.setattr(module, "DreameAPI", make_api)
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    coordinator.async_config_entry_first_refresh = AsyncMock()
    coordinator.start_polling = lambda: None
    coordinator.start_mqtt = lambda: None
    monkeypatch.setattr(module, "DreameWetDryCoordinator", lambda *args: coordinator)
    entry = types.SimpleNamespace(entry_id="legacy-entry", data={
        "username": "user", "password": "pw", "device_id": "test-device", **stored,
    }, options={})

    async def executor(func, *args):
        return func(*args)

    def update_entry(entry, *, data=None, options=None):
        if data is not None:
            entry.data = data
        if options is not None:
            entry.options = options

    hass = types.SimpleNamespace(
        # The Home Assistant country must not replace the historical "DE" login.
        config=types.SimpleNamespace(country="FR"), async_add_executor_job=executor,
        bus=types.SimpleNamespace(async_listen_once=lambda event, callback: stop_listeners.append((event, callback))),
        config_entries=types.SimpleNamespace(
            async_update_entry=update_entry,
            async_forward_entry_setups=AsyncMock(),
        ),
    )
    stop_listeners = []
    entry.async_on_unload = lambda unsub: None
    entry.add_update_listener = lambda fn: None
    assert asyncio.run(module.async_setup_entry(hass, entry))
    assert api_kwargs["country"] == "DE"
    assert api_kwargs["region"] == expected_region
    assert entry.data["country"] == "DE"
    assert entry.data["region"] == expected_region
    # MQTT is stopped on Home Assistant shutdown.
    assert stop_listeners == [("homeassistant_stop", coordinator.async_on_ha_stop)]


@pytest.mark.parametrize("region", ["eu", "us", "sg"])
def test_mqtt_subscribes_with_the_active_cloud_region(component, monkeypatch, region):
    """The MQTT status topic must use the account's backend, not always "eu"."""
    created = {}

    class FakeMqtt:
        def __init__(self, **kwargs):
            created.update(kwargs)

        def start(self):
            created["started"] = True

    monkeypatch.setattr(component["coordinator"], "DreameMqttClient", FakeMqtt)
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    coordinator.api.region = region
    coordinator.api.uid = "uid"
    coordinator.api.access_token = "token"
    coordinator.device_info_raw = {"model": "dreame.hold.w2306e", "bindDomain": "10000.mt.iot.dreame.tech:19973"}
    coordinator.start_mqtt()
    assert created["region"] == region
    assert created["started"] is True


def test_late_mqtt_updates_are_ignored_while_stopping(component):
    """A message arriving during shutdown must not touch a closed loop (from #8)."""
    scheduled = []
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    loop = types.SimpleNamespace(closed=False, is_closed=lambda: loop.closed,
                                 call_soon_threadsafe=lambda *args: scheduled.append(args))
    coordinator.hass = types.SimpleNamespace(loop=loop)
    coordinator._handle_mqtt_update({(2, 1): 4})
    assert len(scheduled) == 1
    coordinator.stopping = True
    coordinator._handle_mqtt_update({(2, 1): 5})
    coordinator.stopping = False
    loop.closed = True
    coordinator._handle_mqtt_update({(2, 1): 6})
    assert len(scheduled) == 1


def test_ha_stop_stops_mqtt_and_polling(component):
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    stopped = []
    coordinator.mqtt = types.SimpleNamespace(stop=lambda: stopped.append("mqtt"))
    coordinator.stop_polling = lambda: stopped.append("poll")

    async def executor(func, *args):
        return func(*args)

    coordinator.hass = types.SimpleNamespace(async_add_executor_job=executor)
    asyncio.run(coordinator.async_on_ha_stop(None))
    assert coordinator.stopping is True
    assert stopped == ["poll", "mqtt"]


@pytest.mark.parametrize("outcome", [False, "error"])
def test_rejected_h14_write_is_reported_to_the_user(component, outcome):
    """A refused command raises in the UI instead of only logging (from #8)."""
    from custom_components.dreame_wet_dry_vacuum.api import DreameAPIError

    coordinator = make_coordinator(component, "dreame.hold.w2306e")

    async def set_prop(siid, piid, value):
        if outcome == "error":
            raise DreameAPIError("timeout")
        return False

    coordinator.async_set_prop = set_prop
    entity_module = component["entity"]
    entity = entity_module.DreameWetDryEntity(coordinator, (23, 1), {"key": "power_wheel"})
    with pytest.raises(component["error"]):
        asyncio.run(entity._set(1))


@pytest.mark.parametrize(("raw", "expected_none"), [(0, True), ("0", True), (1764770000, False)])
def test_h14_timestamp_zero_means_never(component, raw, expected_none):
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    coordinator.data = {"1.47": raw}
    sensor = component["sensor"].DreameWetDrySensor(coordinator, (1, 47))
    assert (sensor.native_value is None) is expected_none


@pytest.mark.parametrize("value", [None, "-1", "x", -1, "3"])
def test_int_or_tolerates_device_garbage(component, value):
    expected = {"3": 3, -1: -1}.get(value, -1)
    assert component["sensor"]._int_or(value, -1) == expected


def test_background_tasks_are_tied_to_the_config_entry(component):
    """Tasks started through the entry are cancelled by HA when it unloads/reloads."""
    coordinator = make_coordinator(component)
    started = []

    class Entry:
        def async_create_background_task(self, hass, coro, name):
            started.append(name)
            coro.close()

    coordinator.config_entry = Entry()
    coordinator.hass = types.SimpleNamespace()

    async def work():
        return None

    coordinator._start_background(work(), "dreame_test")
    assert started == ["dreame_test"]


def test_schedule_day_switch_surfaces_errors_as_ha_error(component):
    from custom_components.dreame_wet_dry_vacuum.api import DreameAPIError

    coordinator = make_coordinator(component)
    coordinator.async_set_h15_schedule_day = AsyncMock(side_effect=DreameAPIError("cloud down"))
    day_switch = component["switch"].DreameWetDryScheduleDaySwitch(coordinator, 1)
    with pytest.raises(component["error"]):
        asyncio.run(day_switch.async_turn_on())


def test_h15_buttons_do_not_include_mapping_refresh(component):
    coordinator = make_coordinator(component)
    added = []
    entry = types.SimpleNamespace(runtime_data=coordinator)
    asyncio.run(component["button"].async_setup_entry(None, entry, added.extend))
    assert added
    assert not hasattr(component["button"], "DreameH15RefreshMappingButton")
    assert all("refresh_mapping" not in entity._attr_unique_id for entity in added)


def test_concurrent_mapping_refresh_is_rejected(component):
    coordinator = make_coordinator(component)
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_scan():
        started.set()
        await release.wait()
        return {"3.1": 100}, {}

    coordinator._read_full_h15_profile = slow_scan

    async def run_two():
        first = asyncio.create_task(coordinator.async_refresh_h15_mapping())
        await started.wait()
        with pytest.raises(component["error"], match="already in progress"):
            await coordinator.async_refresh_h15_mapping()
        release.set()
        await first

    asyncio.run(run_two())


def test_cleaning_record_tolerates_malformed_session_payload_and_still_checks_firmware(component):
    from datetime import UTC, datetime

    coordinator = make_coordinator(component)
    coordinator.hass = types.SimpleNamespace(config=types.SimpleNamespace(time_zone="UTC"))
    coordinator.api.get_clean_statistics = AsyncMock(return_value=[])
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    coordinator.api.get_clean_sessions = AsyncMock(return_value=[
        {"eventTime": now_ms, "valueStr": '{"not": "a list"}'},
        {"eventTime": now_ms, "valueStr": '[{"piid": 189, "value": "bad"}, {"piid": 190, "value": 45}]'},
    ])
    coordinator.api.check_device_version = AsyncMock(return_value={"curVersion": "2.2.0", "hasNewFirmware": False})
    coordinator.async_set_updated_data = lambda data: None
    asyncio.run(coordinator._async_refresh_h15_extras())
    assert coordinator.h15_clean_stats["sessions"][0]["seconds"] in (0, 45)
    assert sum(s["seconds"] for s in coordinator.h15_clean_stats["sessions"]) == 45
    assert coordinator.h15_firmware["curVersion"] == "2.2.0"


def test_cloud_poll_failure_reflects_mqtt_liveness(component):
    from custom_components.dreame_wet_dry_vacuum.api import DreameAPIError

    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    coordinator.snapshot = {"online": True}
    coordinator.api.get_device_snapshot = AsyncMock(side_effect=DreameAPIError("network down"))
    online = component["binary_sensor"].DreameWetDryOnlineSensor(coordinator)
    assert online.is_on is True

    # Without a live MQTT connection, cloud failure must raise UpdateFailed and report offline.
    coordinator.mqtt = types.SimpleNamespace(connected=False)
    with pytest.raises(component["error"]):
        asyncio.run(coordinator._async_update_data())
    assert coordinator.cloud_available is False
    assert online.is_on is False

    # With MQTT connected and cached props, live state continues without false unavailable.
    coordinator.mqtt = types.SimpleNamespace(connected=True)
    data = asyncio.run(coordinator._async_update_data())
    assert data
    assert online.is_on is True


def test_first_refresh_reuses_initial_device_record(component):
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(),
        object(),
        types.SimpleNamespace(
            get_device_snapshot=AsyncMock(return_value={"battery": 80, "online": True}),
            get_status_props=AsyncMock(return_value={}),
            read_properties=AsyncMock(return_value={}),
            access_token="tok",
        ),
        "test-device",
        {"did": "test-device", "model": "dreame.hold.w2306e", "battery": 95, "online": True, "ver": "1.0"},
    )
    coordinator._start_background = lambda coro, name: coro.close()
    asyncio.run(coordinator._async_update_data())
    coordinator.api.get_device_snapshot.assert_not_awaited()
    assert coordinator.snapshot["battery"] == 95
    assert coordinator.snapshot["firmware"] == "1.0"

    asyncio.run(coordinator._async_update_data())
    coordinator.api.get_device_snapshot.assert_awaited_once_with("test-device")
    assert coordinator.snapshot["battery"] == 80


def test_readable_h14_settings_are_not_assumed_state(component):
    from custom_components.dreame_wet_dry_vacuum.const import (
        KNOWN_NUMBER_PROPS,
        KNOWN_SELECT_PROPS,
        KNOWN_SWITCH_PROPS,
    )

    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    sw = component["switch"].DreameWetDrySwitch(coordinator, (1, 3), KNOWN_SWITCH_PROPS[(1, 3)])
    num = component["number"].DreameWetDryNumber(coordinator, (1, 14), KNOWN_NUMBER_PROPS[(1, 14)])
    sel = component["select"].DreameWetDrySelect(coordinator, (23, 1), KNOWN_SELECT_PROPS[(23, 1)])
    non_opt = component["switch"].DreameWetDrySwitch(coordinator, (1, 7), KNOWN_SWITCH_PROPS[(1, 7)])
    # These settings are now read back from the device (H14_LIVE_KEYS), so
    # their state is real rather than assumed.
    assert not getattr(sw, "_attr_assumed_state", False)
    assert not getattr(num, "_attr_assumed_state", False)
    assert not getattr(sel, "_attr_assumed_state", False)
    assert not getattr(non_opt, "_attr_assumed_state", False)


def test_device_id_normalized_to_string_and_firmware_uses_snapshot(component, config_flow_module):
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), object(), -12345678, {"model": "dreame.hold.w2449e", "ver": "1.0"}
    )
    info = component["entity"].build_device_info(coordinator)
    assert info["identifiers"] == {("dreame_wet_dry_vacuum", "-12345678")}

    fw = component["update"].DreameH15FirmwareUpdate(coordinator)
    assert fw.installed_version == "1.0"
    coordinator.snapshot = {"firmware": "1.2"}
    assert fw.installed_version == "1.2"

    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = lambda: None
    flow._async_abort_entries_match = lambda data: None
    entry = asyncio.run(flow._async_create_entry({"did": -12345678, "model": "dreame.hold.w2449e"}))
    assert entry["data"]["device_id"] == "-12345678"


def test_h15_consumable_sensors_have_distinct_names(component):
    from custom_components.dreame_wet_dry_vacuum.const import CONSUMABLE_SENSORS

    coordinator = make_coordinator(component)
    prop_brush = component["sensor"].DreameH15PropertySensor(coordinator, (6, 7))
    prop_filter = component["sensor"].DreameH15PropertySensor(coordinator, (19, 3))
    assert prop_brush._attr_name != "Roller brush remaining"
    assert prop_filter._attr_name != "Filter remaining"
    assert prop_brush._attr_unique_id == "test-device_h15_property_6_7"
    assert prop_filter._attr_unique_id == "test-device_h15_property_19_3"
    pct_brush = component["sensor"].DreameWetDryConsumableSensor(coordinator, CONSUMABLE_SENSORS[0], percentage=True)
    assert pct_brush._attr_translation_key == "consumable_front_brush_percent"


def test_setup_platform_failure_leaks_nothing_and_mqtt_failure_falls_back_to_polling(component, monkeypatch):
    from pathlib import Path

    registry = types.SimpleNamespace(async_update_entity=lambda *a, **k: None, async_remove=lambda *a: None)
    adapter = types.ModuleType("homeassistant.helpers.entity_registry")
    adapter.async_get = lambda hass: registry
    adapter.async_entries_for_config_entry = lambda reg, entry_id: []
    adapter.RegistryEntryDisabler = types.SimpleNamespace(INTEGRATION="integration")
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "entity_registry", adapter, raising=False)
    client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    client.async_get_clientsession = lambda hass: None
    monkeypatch.setitem(sys.modules, client.__name__, client)
    source = Path(component["coordinator"].__file__).with_name("__init__.py")
    spec = importlib.util.spec_from_file_location(
        "custom_components.dreame_wet_dry_vacuum.setup_leak_test", source,
        submodule_search_locations=None,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    events = []
    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(return_value=[{"did": "test-device", "model": "dreame.hold.w2306e"}]),
        get_device_record=AsyncMock(),
    )
    monkeypatch.setattr(module, "DreameAPI", lambda **kwargs: api)
    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    coordinator.async_config_entry_first_refresh = AsyncMock()
    coordinator.start_polling = lambda: events.append("start_polling")
    coordinator.stop_polling = lambda: events.append("stop_polling")
    coordinator.start_mqtt = lambda: (_ for _ in ()).throw(RuntimeError("ssl boom"))
    monkeypatch.setattr(module, "DreameWetDryCoordinator", lambda *args: coordinator)

    async def executor(func, *args):
        return func(*args)

    def update_entry(entry, *, data=None, options=None):
        if data is not None:
            entry.data = data
        if options is not None:
            entry.options = options

    entry = types.SimpleNamespace(
        entry_id="e1",
        data={"username": "u", "password": "p", "country": "DE", "region": "eu", "device_id": "test-device", "_vacuum_entity_removed": 1},
        options={},
        async_on_unload=lambda unsub: None,
        add_update_listener=lambda fn: None,
    )
    hass = types.SimpleNamespace(
        config=types.SimpleNamespace(country="DE"),
        async_add_executor_job=executor,
        bus=types.SimpleNamespace(async_listen_once=lambda *a: None),
        config_entries=types.SimpleNamespace(
            async_update_entry=update_entry,
            async_forward_entry_setups=AsyncMock(side_effect=RuntimeError("platform boom")),
        ),
    )
    with pytest.raises(RuntimeError, match="platform boom"):
        asyncio.run(module.async_setup_entry(hass, entry))
    assert events == []

    # MQTT is optional: a start failure keeps the entry loaded on HTTP polling.
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert events == ["start_polling"]
    assert coordinator.mqtt is None


def test_apply_mqtt_state_is_noop_while_stopping(component):
    coordinator = make_coordinator(component)
    before = dict(coordinator.props)
    updated = []
    scheduled = []
    coordinator.async_set_updated_data = updated.append
    coordinator._schedule_h15_awake_refresh = lambda: scheduled.append(True)
    coordinator.stopping = True
    coordinator._apply_mqtt_state({(3, 1): 42})
    assert coordinator.props == before
    assert updated == []
    assert scheduled == []


def test_h14_status_props_skips_none_and_malformed_keys(component):
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(),
        object(),
        types.SimpleNamespace(
            get_device_snapshot=AsyncMock(return_value={"online": True}),
            get_status_props=AsyncMock(return_value={"3.1": None, "bad_key": 1, "x.y": 2, "2.1": 4}),
            read_properties=AsyncMock(return_value={}),
            access_token="tok",
        ),
        "test-device",
        {"model": "dreame.hold.w2306e"},
    )
    coordinator.props[(3, 1)] = 88
    coordinator._start_background = lambda coro, name: coro.close()
    data = asyncio.run(coordinator._async_update_data())
    assert coordinator.props[(3, 1)] == 88
    assert coordinator.props[(2, 1)] == 4
    assert data["2.1"] == 4


def test_h15_discovery_shares_mapping_lock_with_manual_refresh(component):
    coordinator = make_coordinator(component)
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_scan():
        started.set()
        await release.wait()
        return {"3.1": 100}, {}

    coordinator._read_full_h15_profile = slow_scan

    async def run_race():
        discovery = asyncio.create_task(coordinator._async_discover_h15_properties())
        await started.wait()
        with pytest.raises(component["error"], match="already in progress"):
            await coordinator.async_refresh_h15_mapping()
        release.set()
        await discovery

    asyncio.run(run_race())
    assert coordinator._h15_discovery_done is True


def test_long_list_sensor_state_is_truncated_to_255_with_full_raw_value(component):
    long_list = list(range(100))

    h15_coordinator = make_coordinator(component)
    h15_coordinator.data["4.5"] = long_list
    h15_sensor = component["sensor"].DreameH15PropertySensor(h15_coordinator, (4, 5))
    assert len(h15_sensor.native_value) == 255
    assert h15_sensor.extra_state_attributes["raw_value"] == long_list

    h14_coordinator = make_coordinator(component, "dreame.hold.w2306e")
    h14_coordinator.data["1.28"] = long_list
    h14_sensor = component["sensor"].DreameWetDrySensor(h14_coordinator, (1, 28))
    assert len(h14_sensor.native_value) == 255
    assert h14_sensor.extra_state_attributes["raw_value"] == long_list


def test_config_flow_strips_username_whitespace_on_setup_and_reauth(config_flow_module):
    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.hass = types.SimpleNamespace(config=types.SimpleNamespace(country="FR"))
    seen_usernames = []
    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(return_value=[{"did": "dev-1", "model": "dreame.hold.w2306e"}]),
    )
    flow._api = lambda username, password, region, country: seen_usernames.append(username) or api
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = lambda: None
    flow._async_abort_entries_match = lambda data: None

    result = asyncio.run(
        flow.async_step_user({"username": "  user@example.com  ", "password": "pw", "region": "auto"})
    )
    assert seen_usernames == ["user@example.com"]
    assert result["data"]["username"] == "user@example.com"

    entry = types.SimpleNamespace(data={"username": "  user@example.com  ", "country": "FR", "region": "eu"})
    flow._get_reauth_entry = lambda: entry
    flow.async_update_reload_and_abort = lambda entry, data_updates: data_updates
    updates = asyncio.run(flow.async_step_reauth_confirm({"password": "new-pw"}))
    assert seen_usernames == ["user@example.com", "user@example.com"]
    assert updates == {"username": "user@example.com", "password": "new-pw"}



def _h14_coordinator_with_live(component, live, online=True):
    api = types.SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": online}),
        get_status_props=AsyncMock(return_value={"3.1": 80, "1.4": 0}),
        read_properties=AsyncMock(return_value=live),
        access_token="tok",
    )
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "test-device", {"model": "dreame.hold.w2306e", "did": "test-device"}
    )
    coordinator._initial_record_used = True
    # Collect background tasks instead of scheduling them on a real loop.
    coordinator.background = []
    coordinator._start_background = lambda coro, name: coordinator.background.append(coro)
    return coordinator, api


def test_h14_poll_reads_settings_directly_from_the_device(component):
    """Light, detergent, volume, traction... are not in the cloud cache: read them live."""
    from custom_components.dreame_wet_dry_vacuum.const import H14_LIVE_KEYS

    coordinator, api = _h14_coordinator_with_live(component, {(1, 3): 1, (1, 4): 1, (23, 1): 0, (1, 14): 30})
    data = asyncio.run(coordinator._async_update_data())
    # The refresh itself never waits for the device: a slow answer used to
    # keep the entry in "Initializing" for minutes.
    api.read_properties.assert_not_awaited()
    assert data["3.1"] == 80 and "1.3" not in data
    assert len(coordinator.background) == 1

    asyncio.run(coordinator.background.pop())
    data = coordinator.data
    api.read_properties.assert_awaited_once()
    assert set(api.read_properties.await_args.args[1]) == set(H14_LIVE_KEYS)
    assert {(1, 3), (1, 4), (1, 8), (1, 9), (1, 10), (1, 11), (1, 12), (1, 13), (1, 14), (16, 3), (23, 1)} <= set(H14_LIVE_KEYS)
    assert data["1.3"] == 1 and data["23.1"] == 0 and data["1.14"] == 30
    assert data["1.4"] == 1  # the device's own answer wins over a stale cache value
    assert data["3.1"] == 80


def test_h14_poll_skips_live_reads_while_the_cloud_reports_offline(component):
    coordinator, api = _h14_coordinator_with_live(component, {(1, 3): 1}, online=False)
    asyncio.run(coordinator._async_update_data())
    assert coordinator.background == []
    api.read_properties.assert_not_awaited()


def test_h14_live_read_runs_once_at_a_time_and_survives_errors(component):
    coordinator, api = _h14_coordinator_with_live(component, {(1, 3): 1})

    async def scenario():
        # A read still running is not started twice by the next poll.
        coordinator._h14_live_task = asyncio.get_running_loop().create_future()
        await coordinator._async_update_data()
        assert coordinator.background == []
        coordinator._h14_live_task.cancel()

    asyncio.run(scenario())

    # A failed read is logged at debug level and keeps the known values.
    coordinator.props[(1, 3)] = 0
    api.read_properties.side_effect = RuntimeError("cloud down")
    asyncio.run(coordinator._async_h14_live_read(0))
    assert coordinator.props[(1, 3)] == 0


def test_h15_does_not_use_h14_live_reads(component):
    coordinator = make_coordinator(component)
    assert not hasattr(coordinator.api, "read_properties")
    assert coordinator.is_h15_pro_heat


@pytest.mark.parametrize(("raw", "expected"), [(2, 2.0), (255, None), (-1, None), ("x", None)])
def test_number_out_of_range_marker_is_unknown(component, raw, expected):
    """Out-of-range device markers (e.g. 255) report unknown rather than an impossible value."""
    from custom_components.dreame_wet_dry_vacuum.const import KNOWN_NUMBER_PROPS

    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    number = component["number"].DreameWetDryNumber(coordinator, (16, 1), KNOWN_NUMBER_PROPS[(16, 1)])
    number.native_min_value = number._attr_native_min_value
    number.native_max_value = number._attr_native_max_value
    coordinator.data = {"16.1": raw}
    assert number.native_value == expected


@pytest.mark.parametrize(("key", "inverted"), [((1, 3), False), ((1, 4), False), ((16, 6), False), ((1, 7), True), ((1, 9), True), ((1, 11), True), ((16, 3), True)])
def test_h14_switch_polarity_matches_the_app(component, key, inverted):
    """The app reads 1.7, 1.9 and 1.11 as `state == 0` and writes `v ? 0 : 1`."""
    from custom_components.dreame_wet_dry_vacuum.const import KNOWN_SWITCH_PROPS

    coordinator = make_coordinator(component, "dreame.hold.w2306e")
    coordinator.async_set_prop = AsyncMock(return_value=True)
    sw = component["switch"].DreameWetDrySwitch(coordinator, key, KNOWN_SWITCH_PROPS[key])
    on, off = (0, 1) if inverted else (1, 0)

    coordinator.data = {f"{key[0]}.{key[1]}": on}
    assert sw.is_on is True
    coordinator.data = {f"{key[0]}.{key[1]}": off}
    assert sw.is_on is False
    coordinator.data = {f"{key[0]}.{key[1]}": "x"}
    assert sw.is_on is None

    asyncio.run(sw.async_turn_on())
    coordinator.async_set_prop.assert_awaited_with(key[0], key[1], on)
    asyncio.run(sw.async_turn_off())
    coordinator.async_set_prop.assert_awaited_with(key[0], key[1], off)


W2449N_VOICES = {"English": 2, "Polish": 15, "Swedish": 20, "Norwegian": 21}


def test_w2449n_offers_its_own_voice_languages(component):
    coordinator = make_coordinator(component, "dreame.hold.w2449n")
    coordinator.props[(1, 17)] = 15
    coordinator.data = coordinator._build_data()
    select = component["select"].DreameH15Select(coordinator, (1, 17))
    assert select._attr_unique_id == "test-device_h15_setting_1_17"
    assert select.options == list(W2449N_VOICES)
    assert select.current_option == "Polish"
    sensor = component["sensor"].DreameH15PropertySensor(coordinator, (1, 17))
    assert sensor.native_value == "Polish"
    for option, raw in W2449N_VOICES.items():
        asyncio.run(select.async_select_option(option))
        assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 17): raw}
    # A language of the other models is neither offered nor sent.
    sent = coordinator.api.set_h15_properties.call_count
    with pytest.raises(component["error"]):
        asyncio.run(select.async_select_option("French"))
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_set_h15_setting((1, 17), 4))
    assert coordinator.api.set_h15_properties.call_count == sent


@pytest.mark.parametrize("model", ["dreame.hold.w2449e", "dreame.hold.w2449g"])
def test_other_h15_models_keep_their_voice_languages(component, model):
    coordinator = make_coordinator(component, model)
    coordinator.props[(1, 17)] = 4
    coordinator.data = coordinator._build_data()
    select = component["select"].DreameH15Select(coordinator, (1, 17))
    assert select.options == [
        "English", "German", "French", "Italian", "Spanish", "Dutch", "Portuguese"
    ]
    assert select.current_option == "French"
    assert component["sensor"].DreameH15PropertySensor(coordinator, (1, 17)).native_value == "French"
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_set_h15_setting((1, 17), 15))


@pytest.mark.parametrize("model", ["dreame.hold.w2449e", "dreame.hold.w2449n"])
def test_h15_has_one_clean_water_alert_for_the_warning_and_the_fault(component, model):
    coordinator = make_coordinator(component, model)
    entry = types.SimpleNamespace(runtime_data=coordinator)
    entities = []
    asyncio.run(component["binary_sensor"].async_setup_entry(None, entry, entities.extend))
    alerts = [e for e in entities if getattr(e, "_attr_name", None) == "Clean water tank empty"]
    assert [a._attr_unique_id for a in alerts] == ["test-device_h15_warn_0_1"]
    alert = alerts[0]
    for warn, error, expected in [
        (None, None, None), (0, None, False), (None, 0, False), (0, 0, False),
        (1, 0, True), (0, 1 << 23, True), (None, 1 << 23, True), (1, 1 << 23, True),
        (0, 1 << 12, False),
    ]:
        coordinator.data["4.1"], coordinator.data["4.2"] = warn, error
        assert alert.is_on is expected, (warn, error)


@pytest.mark.parametrize(("model", "has_ratio"), [("dreame.hold.w2449e", True), ("dreame.hold.w2449g", True), ("dreame.hold.w2449n", False)])
def test_cleaning_solution_ratio_only_exists_where_the_vacuum_has_it(component, model, has_ratio):
    coordinator = make_coordinator(component, model)
    entities = []
    entry = types.SimpleNamespace(runtime_data=coordinator)
    asyncio.run(component["select"].async_setup_entry(None, entry, entities.extend))
    assert ("test-device_h15_setting_1_67" in {e._attr_unique_id for e in entities}) is has_ratio
    if has_ratio:
        asyncio.run(coordinator.async_set_h15_setting((1, 67), 3))
        assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 67): 3}
    else:
        with pytest.raises(ValueError):
            asyncio.run(coordinator.async_set_h15_setting((1, 67), 3))
        coordinator.api.set_h15_properties.assert_not_called()


def _answers(values):
    return AsyncMock(return_value=[
        {"siid": s, "piid": p, "code": 0, "value": value} for (s, p), value in values.items()
    ])


def test_state_read_before_a_refused_command_is_shown(component):
    coordinator = make_coordinator(component)
    coordinator.props.update({(1, 28): 4, (3, 1): 90, (1, 8): 4, (4, 2): 0})
    coordinator.data = coordinator._build_data()
    coordinator.api.get_properties = _answers({(1, 28): 28})
    with pytest.raises(ValueError, match="idle device"):
        asyncio.run(coordinator.async_send_h15_command("start_self_clean"))
    coordinator.api.set_h15_properties.assert_not_called()
    assert coordinator.data["1.28"] == 28


def test_lifting_arm_read_before_a_refused_change_is_shown(component):
    coordinator = make_coordinator(component)
    coordinator.api.get_properties = _answers({(24, 1): 40})
    with pytest.raises(ValueError, match="lifting arm"):
        asyncio.run(coordinator.async_set_h15_setting((24, 1), 1, arm_bit=2))
    assert coordinator.data["24.1"] == 40
    # The cloud cache cannot replace what the vacuum said.
    coordinator._apply_h15_values({"24.1": 2}, from_cache=True)
    assert coordinator.props[(24, 1)] == 40


def test_reading_unchanged_values_or_stopping_updates_nothing(component):
    coordinator = make_coordinator(component)
    updates = []
    coordinator.async_set_updated_data = updates.append
    coordinator.api.get_properties = _answers({(16, 1): 2})
    asyncio.run(coordinator._async_read_control_properties({(16, 1)}))
    assert updates == []
    coordinator.stopping = True
    coordinator.new_prop_callback = updates.append
    coordinator.api.get_properties = _answers({(16, 1): 3, (1, 28): 4})
    asyncio.run(coordinator._async_read_control_properties({(16, 1), (1, 28)}))
    assert updates == []


def test_scan_never_asks_for_the_serial_number(component):
    keys = component["coordinator"].DreameWetDryCoordinator._all_h15_scan_keys()
    assert "1.5" not in keys
    assert {"1.4", "1.6", "2.5", "100.120"} <= set(keys)
    assert len(keys) == 41 * 120 - 1


@pytest.mark.parametrize("event_time", [10**15, 10**18, 10**25, -(10**25)])
def test_cleaning_record_skips_an_impossible_date(component, event_time):
    from datetime import UTC, datetime

    coordinator = make_coordinator(component)
    coordinator.hass = types.SimpleNamespace(config=types.SimpleNamespace(time_zone="UTC"))
    coordinator.api.get_clean_statistics = AsyncMock(return_value=[])
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    coordinator.api.get_clean_sessions = AsyncMock(return_value=[
        {"eventTime": event_time, "valueStr": "[]"}, {"eventTime": now_ms, "valueStr": "[]"},
    ])
    coordinator.api.check_device_version = AsyncMock(return_value={"curVersion": "2.2.0"})
    asyncio.run(coordinator._async_refresh_h15_extras())
    assert len(coordinator.h15_clean_stats["sessions"]) == 1
    assert coordinator.h15_firmware["curVersion"] == "2.2.0"
