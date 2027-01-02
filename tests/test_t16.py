"""Tests for the T16 Pro Heat model profile, full controls, sensors, and migration."""
import asyncio
import dataclasses
import importlib
import logging
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from custom_components.dreame_wet_dry_vacuum.const import (
    CONSUMABLE_SENSORS,
    H15_GENERAL_SENSOR_KEYS,
    H15_MAINTENANCE_SENSOR_KEYS,
    H15_PRIMARY_ALERT_KEYS,
    T16_CLEANING_MODE_MAP,
    T16_CONTROL_KEYS,
    T16_DETERGENT_MODE_MAP,
    T16_PRIMARY_SELECT_KEYS,
    T16_SWITCH_SETTINGS,
    build_h15_command_plan,
    build_h15_write_plan,
)
from custom_components.dreame_wet_dry_vacuum.diagnostics import (
    REDACTED,
    build_diagnostics,
)


def _make_t16_coordinator(
    component,
    model="dreame.hold.w2625l",
    display_name="Dreame T16 Pro Heat",
):
    api = types.SimpleNamespace(
        get_properties=AsyncMock(return_value=[]),
        set_h15_properties=AsyncMock(return_value=True),
        get_device_snapshot=AsyncMock(return_value={"online": True, "battery": 85}),
        get_status_props=AsyncMock(return_value={}),
        get_status_rows=AsyncMock(return_value={}),
        access_token="tok",
        region="eu",
    )
    device_info = {
        "did": "t16-device",
        "model": model,
        "ver": "1.2.0_0100",
        "deviceInfo": {"displayName": display_name},
    }
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), api, "t16-device", device_info
    )
    coordinator.props.update(
        {
            (1, 3): 1,
            (1, 4): 1,
            (1, 7): 0,
            (1, 8): 4,
            (1, 9): 0,
            (1, 10): 3,
            (1, 14): 30,
            (1, 28): 4,
            (3, 1): 85,
            (4, 1): 0,
            (4, 2): 0,
            (4, 6): 0,
            (6, 7): 3500,
            (7, 7): -1,
            (16, 1): 2,
            (16, 2): 2,
            (16, 6): 1,
            (16, 7): 4,
            (16, 8): 0,
            (19, 3): 3550,
            (24, 1): 2,
        }
    )
    coordinator.data = coordinator._build_data()
    return coordinator


# ---------------------------------------------------------------------------
# Profile resolution & metadata matching
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "override", "expected_key"),
    [
        # Verified T16 Pro Heat cloud model resolves directly
        ("dreame.hold.w2625l", None, "t16_pro_heat"),
        ("DREAME.HOLD.W2625L", None, "t16_pro_heat"),
        ("  dreame.hold.w2625l  ", None, "t16_pro_heat"),
        # Unverified regional variants and SKUs stay read-only generic unless overridden
        ("dreame.hold.w2625a", None, "generic"),
        ("dreame.hold.w2625e", None, "generic"),
        ("dreame.hold.hhr58a", None, "generic"),
        ("dreame.hold.hhv58a", None, "generic"),
        ("dreame.hold.w2619g", None, "generic"),
        ("dreame.vacuum.r2449", None, "generic"),
        # Explicit profile option override works for unconfirmed variants
        ("dreame.hold.w2625a", "t16_pro_heat", "t16_pro_heat"),
        ("dreame.hold.hhr58a", "t16_pro_heat", "t16_pro_heat"),
        # Known models keep their exact profile
        ("dreame.hold.w2306e", None, "h14_pro"),
        ("dreame.hold.w2449e", None, "h15_pro_heat"),
    ],
)
def test_t16_profile_detection_and_negative_guards(
    component, model, override, expected_key
):
    models = component["models"]
    resolved = models.get_profile(model, override=override)
    assert resolved.key == expected_key


def test_t16_coordinator_flags_and_separate_settings_store(component, monkeypatch):
    seen_stores = []

    class RecordingStore:
        def __init__(self, hass, version, key):
            seen_stores.append(key)

        async def async_load(self):
            return None

        def async_delay_save(self, *args, **kwargs):
            pass

    monkeypatch.setattr(component["coordinator"], "Store", RecordingStore)
    t16 = _make_t16_coordinator(component)
    assert t16.profile.key == "t16_pro_heat"
    assert t16.is_t16 is True
    assert t16.is_pro_heat is True
    assert t16.is_h15_pro_heat is False
    assert t16.is_generic is False
    assert "status_group" not in t16.data
    assert seen_stores[-1] == "dreame_wet_dry_vacuum.t16-device.t16_settings"


# ---------------------------------------------------------------------------
# Entity platforms & T16-specific controls
# ---------------------------------------------------------------------------


def test_t16_platforms_create_full_entities(component):
    coordinator = _make_t16_coordinator(component)
    entry = types.SimpleNamespace(runtime_data=coordinator)

    # Selects: 7 verified T16 dropdowns (no ghost hot-water 16.8, traction 23.1,
    # moisture 26.3, or wash-mode 1.8)
    selects = []
    asyncio.run(component["select"].async_setup_entry(None, entry, selects.extend))
    assert len(selects) == len(T16_PRIMARY_SELECT_KEYS) == 7
    select_keys = {s._key for s in selects}
    assert select_keys == {
        (16, 7),
        (16, 1),
        (16, 2),
        (1, 10),
        (1, 67),
        (1, 77),
        (1, 17),
    }

    # Switches: 2 operational task switches (Self-cleaning, Drying) + 4 T16 settings
    # + 7 schedule weekday switches = 13
    switches = []
    asyncio.run(component["switch"].async_setup_entry(None, entry, switches.extend))
    assert set(T16_SWITCH_SETTINGS) == {(1, 7), (1, 9), (1, 4), (16, 6)}
    assert len(switches) == 2 + 4 + 7 == 13
    tkeys = {s._attr_translation_key for s in switches}
    assert "light_control" not in tkeys
    assert {"auto_mix_detergent", "t16_self_cleaning", "t16_drying"} <= tkeys
    assert all("_attr_name" not in s.__dict__ for s in switches)

    # Numbers: only voice volume on T16 (scheduled time 1.76 is a native TimeEntity)
    numbers = []
    asyncio.run(component["number"].async_setup_entry(None, entry, numbers.extend))
    assert [n._key for n in numbers] == [(1, 14)]
    vol = numbers[0]
    assert vol._attr_translation_key == "h15_volume"
    assert "_attr_name" not in vol.__dict__

    # Buttons: resume_self_clean + the 2 maintenance reset buttons on T16
    buttons = []
    asyncio.run(component["button"].async_setup_entry(None, entry, buttons.extend))
    by_cmd = {b._command: b for b in buttons}
    assert set(by_cmd) == {
        "resume_self_clean",
        "reset_front_brush",
        "reset_filter",
    }
    assert by_cmd["reset_front_brush"].available is True
    assert by_cmd["reset_filter"].available is True
    assert by_cmd["resume_self_clean"].available is False  # only available when paused
    assert all("_attr_name" not in b.__dict__ and b._attr_translation_key for b in buttons)

    # Binary sensors: online + charging + 10 deduplicated alerts (single Clean water tank empty)
    binaries = []
    asyncio.run(
        component["binary_sensor"].async_setup_entry(None, entry, binaries.extend)
    )
    assert len(binaries) == 2 + len(H15_PRIMARY_ALERT_KEYS) == 12
    clean_empty = [
        b for b in binaries if getattr(b, "_attr_translation_key", None) == "clean_water_empty"
    ]
    assert len(clean_empty) == 1
    assert all("_attr_name" not in b.__dict__ and b._attr_translation_key for b in binaries)
    charging = next(b for b in binaries if getattr(b, "_key", None) == "charging")
    assert charging.is_on is True
    alert = clean_empty[0]
    assert alert.extra_state_attributes["mapping_source"] == "Dreamehome T16 Pro Heat warning table"
    # Triggers on either 4.1 bit 0 (mopping warning) or 4.2 bit 23 (dock self-clean fault)
    assert alert.is_on is False
    coordinator.data["4.1"] = 1
    assert alert.is_on is True
    coordinator.data["4.1"] = 0
    coordinator.data["4.2"] = 1 << 23
    assert alert.is_on is True
    coordinator.data["4.2"] = 0

    # Sensors: curated property sensors, clean-time, sessions & 4 consumables
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, entry, sensors.extend))
    assert all("_attr_name" not in s.__dict__ and s._attr_translation_key for s in sensors)
    prop_sensors = [
        s for s in sensors if isinstance(s, component["sensor"].DreameH15PropertySensor)
    ]
    assert {s._key for s in prop_sensors} <= H15_GENERAL_SENSOR_KEYS | H15_MAINTENANCE_SENSOR_KEYS
    consumables = [
        s for s in sensors if isinstance(s, component["sensor"].DreameWetDryConsumableSensor)
    ]
    assert {c._attr_translation_key for c in consumables} == {
        "consumable_front_brush",
        "consumable_front_brush_percent",
        "consumable_filter",
        "consumable_filter_percent",
    }
    pct_brush = next(
        c for c in consumables if c._attr_translation_key == "consumable_front_brush_percent"
    )
    assert pct_brush._attr_native_unit_of_measurement == "%"
    assert pct_brush.native_value == int(3500 / 3600 * 100)

    # Time platform exposes a native HH:MM clock picker for 1.76 on T16
    from datetime import time as dt_time

    coordinator.props[(1, 76)] = 47700  # 13:15
    coordinator.props[(1, 77)] = 11111
    coordinator.data = coordinator._build_data()
    times = []
    asyncio.run(component["time"].async_setup_entry(None, entry, times.extend))
    assert len(times) == 1
    sched_time = times[0]
    assert sched_time._attr_translation_key == "t16_schedule_time"
    assert "_attr_name" not in sched_time.__dict__
    assert sched_time.native_value == dt_time(13, 15)
    asyncio.run(sched_time.async_set_value(dt_time(8, 30)))
    assert coordinator.api.set_h15_properties.call_args.args[1] == {
        (1, 76): 8 * 3600 + 30 * 60,
        (1, 77): 11111,
    }
    assert sched_time.native_value == dt_time(8, 30)

    # Update platform exposes OTA firmware status
    updates = []
    asyncio.run(component["update"].async_setup_entry(None, entry, updates.extend))
    assert len(updates) == 1
    assert updates[0]._attr_translation_key == "t16_firmware"
    assert "_attr_name" not in updates[0].__dict__
    assert updates[0].installed_version == "1.2.0_0100"


def test_t16_inverted_auto_detergent_and_four_dosing_levels(component):
    coordinator = _make_t16_coordinator(component)
    # On w2625l, 1.4 is inverted: 0 = ON, 1 = OFF; 1.3 (headlight) is NOT writable
    coordinator.props[(1, 4)] = 0
    coordinator.data = coordinator._build_data()

    sw = component["switch"].DreameH15Switch(coordinator, (1, 4))
    assert sw._attr_translation_key == "auto_mix_detergent"
    assert "_attr_name" not in sw.__dict__
    assert sw.available is True
    assert sw.is_on is True
    assert sw.extra_state_attributes["write_source"] == "Dreamehome T16 Pro Heat app"

    asyncio.run(sw.async_turn_off())
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 4): 1}
    assert sw.is_on is False

    asyncio.run(sw.async_turn_on())
    assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 4): 0}
    assert sw.is_on is True

    with pytest.raises(ValueError):
        build_h15_write_plan((1, 3), 1, {}, profile_key="t16_pro_heat")
    with pytest.raises(ValueError):
        build_h15_write_plan((1, 4), 0, {}, profile_key="h15_pro_heat")

    # 4 hardware-verified T16 detergent levels on 1.67: 2=intelligent, 4=high, 5=normal, 6=gentle
    from custom_components.dreame_wet_dry_vacuum.const import T16_SELECT_OPTIONS

    assert T16_DETERGENT_MODE_MAP == {
        2: "Intelligent",
        4: "High",
        5: "Normal",
        6: "Gentle",
    }
    ratio = component["select"].DreameH15Select(coordinator, (1, 67))
    assert ratio._attr_translation_key == "t16_detergent_ratio"
    assert "_attr_name" not in ratio.__dict__
    assert ratio.options == ["intelligent", "high", "normal", "gentle"]
    for code, option_key in T16_SELECT_OPTIONS[(1, 67)].items():
        asyncio.run(ratio.async_select_option(option_key))
        assert coordinator.api.set_h15_properties.call_args.args[1] == {(1, 67): code}
        assert ratio.current_option == option_key

    prop_sensor = component["sensor"].DreameH15PropertySensor(coordinator, (1, 67))
    coordinator.data["1.67"] = 6
    assert prop_sensor.native_value == "Gentle"


def test_t16_command_and_companion_plans_handle_hot_wash_and_sleeping_dry(component):
    # Hot-water self-clean code 5 is preserved as companion and valid start mode on T16
    plan = build_h15_write_plan(
        (1, 10), 3, {(1, 8): 5}, profile_key="t16_pro_heat"
    )
    assert plan == {
        (1, 8): 5,
        (1, 10): 3,
        (1, 81): 5,
        (1, 82): 3,
        (1, 75): 5,
        (1, 83): 3,
    }
    assert (
        build_h15_command_plan(
            "start_self_clean",
            {(1, 28): 4, (3, 1): 50, (1, 8): 5},
            profile_key="t16_pro_heat",
        )
        == {(1, 1): 5}
    )

    # Start drying works on T16 even before a sleeping vacuum has reported 1.10
    assert (
        build_h15_command_plan(
            "start_self_dry", {(1, 28): 7}, profile_key="t16_pro_heat"
        )
        == {(1, 2): 1}
    )
    # Invalid reported drying mode is still rejected
    with pytest.raises(ValueError, match="Unknown drying mode"):
        build_h15_command_plan(
            "start_self_dry", {(1, 28): 7, (1, 10): 99}, profile_key="t16_pro_heat"
        )


def test_t16_settings_persistence_excludes_ghost_keys_and_fake_defaults(component):
    coordinator = _make_t16_coordinator(component)
    assert (1, 4) in T16_CONTROL_KEYS
    assert (1, 3) not in T16_CONTROL_KEYS
    assert (24, 1) not in T16_CONTROL_KEYS
    coordinator.props.clear()

    class Cache:
        async def async_load(self):
            return {"values": {"1.3": 0, "1.4": 0, "1.67": 5, "24.1": 112, "3.1": 90}}

        def async_delay_save(self, *args, **kwargs):
            pass

    coordinator._h15_settings_store = Cache()
    asyncio.run(coordinator._async_restore_h15_settings())
    assert coordinator.props[(1, 4)] == 0
    assert coordinator.props[(1, 67)] == 5
    assert (1, 3) not in coordinator.props
    assert (24, 1) not in coordinator.props
    assert (26, 2) not in coordinator.props
    assert coordinator.h15_app_defaults == set()
    assert (3, 1) not in coordinator.props


def test_t16_live_targeted_read_uses_small_chunks_and_poll_schedules_awake_refresh(
    component, monkeypatch
):
    coordinator = _make_t16_coordinator(component)
    batch_sizes = []

    async def fake_get_props(did, chunk):
        batch_sizes.append(len(chunk))
        return [{"siid": p["siid"], "piid": p["piid"], "code": 0, "value": 1} for p in chunk[:1]]

    coordinator.api.get_properties = fake_get_props
    live = asyncio.run(coordinator._get_h15_targeted_live_props())
    assert batch_sizes and max(batch_sizes) <= 15
    assert live

    # Subsequent online polls schedule throttled live settings refresh even without MQTT
    coordinator._h15_discovery_done = True
    coordinator._h15_poll_keys = ["3.1"]
    coordinator._initial_record_used = True
    scheduled = []
    coordinator._start_background = lambda coro, name: scheduled.append(name) or coro.close()
    asyncio.run(coordinator._async_update_data())
    assert "dreame_h15_awake_refresh" in scheduled


def test_t16_diagnostics_redacts_secrets_and_includes_t16_section(component):
    coordinator = _make_t16_coordinator(component)
    coordinator.props[(1, 5)] = "W2625L00EU0000000"
    coordinator.h15_firmware = {"curVersion": "1.2.0_0100", "did": "secret-did"}
    coordinator.snapshot = {"battery": 85, "online": True, "mac": "AA:BB:CC:DD:EE:FF"}
    entry_data = {
        "username": "user@example.com",
        "password": "secret",
        "device_id": "t16-device",
        "device_model": "dreame.hold.w2625l",
        "device_name": "Dreame T16 Pro Heat",
    }
    diag = build_diagnostics(coordinator, entry_data)
    assert diag["h15_pro_heat_profile"] is False
    assert "h15" not in diag
    assert diag["props"]["1.5"] == REDACTED
    assert "W2625L00EU0000000" not in str(diag)
    assert diag["profile"] == {
        "key": "t16_pro_heat",
        "name": "T16 Pro Heat",
        "tested": True,
        "writable": True,
        "override": None,
    }
    assert diag["t16"] == {
        "app_default_props": [],
        "firmware": {"curVersion": "1.2.0_0100", "did": REDACTED},
    }
    assert "secret-did" not in str(diag)
    assert "AA:BB:CC:DD:EE:FF" not in str(diag)
    assert CONSUMABLE_SENSORS[0]["key"] == "front_brush"


# ---------------------------------------------------------------------------
# Setup, upgrade from generic read-only mode, and registry cleanup isolation
# ---------------------------------------------------------------------------


def _run_t16_setup(
    component,
    monkeypatch,
    *,
    model="dreame.hold.w2625l",
    display_name="Dreame T16 Pro Heat",
    entries=None,
    entry_data=None,
    options=None,
    initial_props=None,
    module_name="t16_setup_test",
):
    if entries is None:
        entries = []
    removed = []

    def remove_entity(entity_id):
        removed.append(entity_id)
        entries[:] = [e for e in entries if e.entity_id != entity_id]

    registry = types.SimpleNamespace(
        async_remove=remove_entity,
        async_update_entity=lambda *a, **k: None,
    )
    adapter = types.ModuleType("homeassistant.helpers.entity_registry")
    adapter.async_get = lambda hass: registry
    adapter.async_entries_for_config_entry = lambda reg, entry_id: entries
    adapter.RegistryEntryDisabler = types.SimpleNamespace(INTEGRATION="integration")
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    monkeypatch.setattr(
        sys.modules["homeassistant.helpers"], "entity_registry", adapter, raising=False
    )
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

    device_record = {"did": "dev1", "model": model}
    if display_name is not None:
        device_record["deviceInfo"] = {"displayName": display_name}

    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(return_value=[device_record]),
        get_device_record=AsyncMock(return_value=device_record),
    )
    monkeypatch.setattr(module, "DreameAPI", lambda **kwargs: api)

    created = []
    real_cls = module.DreameWetDryCoordinator

    def fake_coordinator(hass, entry, api_obj, device_id, device_info, profile):
        coord = real_cls(hass, entry, api_obj, device_id, device_info, profile)
        if initial_props:
            coord.props.update(initial_props)
            coord.data = coord._build_data()
        coord.async_config_entry_first_refresh = AsyncMock()
        coord.start_polling = lambda: None
        coord.stop_polling = lambda: None
        coord.start_mqtt = lambda: None
        created.append(coord)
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
        entry_id="entry-t16",
        data={
            "username": "u",
            "password": "p",
            "country": "DE",
            "region": "eu",
            "device_id": "dev1",
            "_vacuum_entity_removed": 1,
            **(entry_data or {}),
        },
        options=dict(options or {}),
        async_on_unload=lambda unsub: None,
        add_update_listener=lambda fn: None,
    )
    forward_mock = AsyncMock()
    hass = types.SimpleNamespace(
        config=types.SimpleNamespace(country="DE"),
        async_add_executor_job=executor,
        bus=types.SimpleNamespace(async_listen_once=lambda *a: None),
        config_entries=types.SimpleNamespace(
            async_update_entry=update_entry,
            async_forward_entry_setups=forward_mock,
            async_unload_platforms=AsyncMock(return_value=True),
        ),
    )

    return module, hass, entry, created, forward_mock, removed


def test_t16_upgrade_from_generic_cleans_stale_entities_once_and_preserves_shared(
    component, monkeypatch, caplog
):
    entries = [
        # Stale generic read-only sensors -> must be removed once
        types.SimpleNamespace(
            entity_id="sensor.status", domain="sensor", unique_id="dev1_2.1", disabled_by=None
        ),
        types.SimpleNamespace(
            entity_id="sensor.battery_old", domain="sensor", unique_id="dev1_3.1", disabled_by=None
        ),
        # Stale H14 switch (if user had forced H14 Pro before) -> must be removed once
        types.SimpleNamespace(
            entity_id="switch.light_old",
            domain="switch",
            unique_id="dev1_light_control",
            disabled_by=None,
        ),
        # Shared online/charging & Pro Heat entities -> must be preserved
        types.SimpleNamespace(
            entity_id="binary_sensor.online",
            domain="binary_sensor",
            unique_id="dev1_online",
            disabled_by=None,
        ),
        types.SimpleNamespace(
            entity_id="binary_sensor.charging",
            domain="binary_sensor",
            unique_id="dev1_charging",
            disabled_by=None,
        ),
        types.SimpleNamespace(
            entity_id="sensor.battery_pro_heat",
            domain="sensor",
            unique_id="dev1_h15_property_3_1",
            disabled_by=None,
        ),
        types.SimpleNamespace(
            entity_id="sensor.brush_pct",
            domain="sensor",
            unique_id="dev1_consumable_front_brush_percent",
            disabled_by=None,
        ),
    ]
    module, hass, entry, created, forward_mock, removed = _run_t16_setup(
        component,
        monkeypatch,
        entries=entries,
        entry_data={"_profile_schema": 1},
        module_name="t16_mig_from_generic",
    )
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert "not supported yet" not in caplog.text
    assert created[0].profile == component["models"].T16_PRO_HEAT
    forward_mock.assert_awaited_once_with(
        entry, component["models"].T16_PRO_HEAT.platforms
    )
    assert entry.data["_t16_entity_schema"] == 1
    assert set(removed) == {
        "sensor.status",
        "sensor.battery_old",
        "switch.light_old",
    }
    assert {e.entity_id for e in entries} == {
        "binary_sensor.online",
        "binary_sensor.charging",
        "sensor.battery_pro_heat",
        "sensor.brush_pct",
    }

    # Runs only once: a second setup does not remove anything again
    entries.append(
        types.SimpleNamespace(
            entity_id="sensor.user_custom", domain="sensor", unique_id="dev1_2.1", disabled_by=None
        )
    )
    removed.clear()
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []


def test_t16_legacy_entry_without_profile_schema_is_not_pinned_to_h14(
    component, monkeypatch
):
    module, hass, entry, created, _, _ = _run_t16_setup(
        component,
        monkeypatch,
        entry_data={},  # pre-profile-schema entry
        module_name="t16_pre_schema",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert entry.data["_profile_schema"] == 1
    assert "profile" not in entry.options
    assert created[0].profile == component["models"].T16_PRO_HEAT


@pytest.mark.parametrize(
    ("model", "display_name", "extra_data"),
    [
        ("dreame.hold.w2306e", "Dreame H14 Pro", {"_h14_layout_schema": 1}),
        ("dreame.hold.w2318b", "Dreame H14 Dual", {}),
        (
            "dreame.hold.w2449e",
            "Dreame H15 Pro Heat",
            {
                "_h15_entity_schema": 2,
                "_h15_controls_schema": 2,
                "_h15_layout_schema": 2,
                "_h15_mapping_button_removed": 1,
                "_generic_sensors_removed": 1,
            },
        ),
        ("dreame.hold.w9999x", "Dreame Unknown Vacuum", {}),
    ],
)
def test_t16_cleanup_never_touches_other_models(
    component, monkeypatch, model, display_name, extra_data
):
    entries = [
        types.SimpleNamespace(
            entity_id="sensor.status", domain="sensor", unique_id="dev1_2.1", disabled_by=None
        ),
        types.SimpleNamespace(
            entity_id="sensor.battery", domain="sensor", unique_id="dev1_3.1", disabled_by=None
        ),
    ]
    module, hass, entry, _, _, removed = _run_t16_setup(
        component,
        monkeypatch,
        model=model,
        display_name=display_name,
        entries=entries,
        entry_data={"_profile_schema": 1, **extra_data},
        module_name=f"t16_skip_{model.replace('.', '_')}",
    )
    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    assert removed == []
    assert "_t16_entity_schema" not in entry.data


def test_t16_w2625l_work_states_and_movement_rejection(component):
    coord = _make_t16_coordinator(component, model="dreame.hold.w2625l")
    state_sensor = component["sensor"].DreameH15PropertySensor(coord, (1, 28))
    assert state_sensor._attr_translation_key == "t16_work_state"
    assert "_attr_name" not in state_sensor.__dict__
    for code, expected in (
        (47, "mopping"),
        (49, "steam_self_cleaning"),
        (50, "self_cleaning_paused"),
        (51, "mopping"),
        (52, "mopping"),
    ):
        coord.data["1.28"] = code
        assert state_sensor.native_value == expected
        assert state_sensor.extra_state_attributes["raw_value"] == code

    # Stop & resume work on w2625l steam/hot self-cleaning codes 49 and 50
    assert (
        build_h15_command_plan("stop_self_clean", {(1, 28): 49}, profile_key="t16_pro_heat")
        == {(1, 1): 0}
    )
    assert (
        build_h15_command_plan("resume_self_clean", {(1, 28): 50}, profile_key="t16_pro_heat")
        == {(1, 1): 1}
    )
    # Remote movement is rejected on T16 Pro Heat
    with pytest.raises(ValueError, match="not supported on T16 Pro Heat"):
        build_h15_command_plan("move_forward", {(10, 1): 2}, profile_key="t16_pro_heat")


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("dreame.hold.w2625l", "t16_pro_heat"),
        ("dreame.hold.w2625a", "generic"),
        ("dreame.hold.w2625e", "generic"),
        ("dreame.hold.w2625z", "generic"),
    ],
)
def test_t16_only_verified_w2625l_resolves_to_writable_profile(
    component, model, expected
):
    models = component["models"]
    assert models.get_profile(model).key == expected


def test_t16_mopping_and_schedule_controls_when_custom_off_or_unscheduled(
    component,
):
    coord = _make_t16_coordinator(component)
    # Simulate real w2625l state: Custom cleaning = 0, firmware reports 16.8 = 2 in background,
    # and no 16.1/16.2/1.77 yet.
    coord.props.pop((16, 1), None)
    coord.props.pop((16, 2), None)
    coord.props.pop((1, 77), None)
    coord.props[(16, 8)] = 2
    coord.props[(16, 6)] = 0
    coord.props[(1, 76)] = 7200
    coord.data = coord._build_data()

    mode = component["select"].DreameH15Select(coord, (16, 7))
    water = component["select"].DreameH15Select(coord, (16, 2))
    suction = component["select"].DreameH15Select(coord, (16, 1))
    assert mode.available and water.available and suction.available
    assert T16_CLEANING_MODE_MAP == {
        1: "Eco Mode",
        8: "Wood Floor Care Mode",
        4: "Personalized Mode",
    }
    assert mode._attr_translation_key == "t16_cleaning_mode"
    assert mode.options == ["eco", "wood_floor", "personalized"]

    # Eco Mode (1) sets Gentle suction (1) + Standard water (2) + Custom on (16.6=1)
    asyncio.run(mode.async_select_option("eco"))
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (16, 7): 1,
        (16, 1): 1,
        (16, 2): 2,
        (16, 6): 1,
    }
    # Wood Floor Care Mode (8) keeps Standard water (2) and current suction
    asyncio.run(mode.async_select_option("wood_floor"))
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (16, 7): 8,
        (16, 1): 1,
        (16, 2): 2,
        (16, 6): 1,
    }
    prop_mode_sensor = component["sensor"].DreameH15PropertySensor(coord, (16, 7))
    assert prop_mode_sensor.native_value == "Wood Floor Care Mode"

    # Suction remains available & writable even while firmware reports 16.8 = 2;
    # selecting Strong (3) switches mode to Personalized (4) + Custom on (16.6=1)
    assert suction.available is True
    asyncio.run(suction.async_select_option("strong"))
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (16, 1): 3,
        (16, 2): 2,
        (16, 7): 4,
        (16, 6): 1,
    }
    # 16.8 (Hot water mode) is rejected on T16 Pro Heat
    with pytest.raises(ValueError):
        build_h15_write_plan((16, 8), 2, coord.props, profile_key="t16_pro_heat")

    # Weekday switches stay unavailable while 1.77 is unknown so existing app
    # schedules are never overwritten; once 1.77 is known, toggling preserves days.
    monday = component["switch"].DreameWetDryScheduleDaySwitch(coord, 1)
    assert monday.is_on is None
    assert monday.available is False
    with pytest.raises(component["error"], match="1.77"):
        asyncio.run(monday.async_turn_on())
    coord.props[(1, 77)] = 100  # Wednesday already scheduled
    coord.data = coord._build_data()
    assert monday.available is True
    assert monday.is_on is False
    asyncio.run(monday.async_turn_on())
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (1, 77): 101,
        (1, 76): 7200,
    }


def test_t16_wakeup_bypasses_throttle_and_limits_post_discovery_live_reads(component):
    from custom_components.dreame_wet_dry_vacuum.const import T16_LIVE_CONTROL_KEYS

    coord = _make_t16_coordinator(component)
    calls = []

    async def fake_read_props(did, keys, *, chunk_size=10, attempts=3):
        calls.append((len(keys), chunk_size, attempts))
        return {k: 1 for k in keys[:2]}

    coord.api.read_properties = fake_read_props
    # Initial discovery includes the one-time probe batch
    live = asyncio.run(coord._get_h15_targeted_live_props())
    assert len(calls) == 2
    assert calls[0] == (len(T16_LIVE_CONTROL_KEYS), 8, 3)
    assert calls[1][2] == 1
    assert live

    # After discovery, periodic refreshes read ONLY T16_LIVE_CONTROL_KEYS
    calls.clear()
    coord._h15_discovery_done = True
    asyncio.run(coord._get_h15_targeted_live_props())
    assert calls == [(len(T16_LIVE_CONTROL_KEYS), 8, 3)]

    # Awake refresh -> falls asleep inside throttle window -> wakes up -> immediate refresh!
    scheduled = []
    coord._start_background = lambda coro, name: scheduled.append(name) or coro.close()
    coord.props[(1, 28)] = 4  # Awake
    coord._schedule_h15_awake_refresh()
    assert len(scheduled) == 1
    # Falls asleep inside the 4-min throttle window -> throttled, but records sleeping=True
    coord.props[(1, 28)] = 7
    coord._schedule_h15_awake_refresh()
    assert len(scheduled) == 1
    # Wakes up inside the window -> immediately schedules a fresh live read!
    coord.props[(1, 28)] = 4
    coord._schedule_h15_awake_refresh()
    assert len(scheduled) == 2

    # H15 wake-refresh behaviour remains completely unchanged (no wake-up bypass)
    h15_api = types.SimpleNamespace(
        get_properties=AsyncMock(return_value=[]),
        set_h15_properties=AsyncMock(return_value=True),
    )
    h15 = component["coordinator"].DreameWetDryCoordinator(
        object(), object(), h15_api, "h15-dev", {"model": "dreame.hold.w2449e"}
    )
    h15_scheduled = []
    h15._start_background = (
        lambda coro, name: h15_scheduled.append(name) or coro.close()
    )
    h15.props[(1, 28)] = 7
    h15._schedule_h15_awake_refresh()
    assert len(h15_scheduled) == 1
    h15.props[(1, 28)] = 4
    h15._schedule_h15_awake_refresh()
    assert len(h15_scheduled) == 1


def test_t16_filters_hardware_unsupported_minus_one_entities_without_deleting_on_restart(
    component, monkeypatch
):
    coord = _make_t16_coordinator(component)
    coord.props.update({(24, 1): -1, (1, 77): -1, (1, 76): -1, (26, 3): -1, (100, 1): -1})
    coord.data = coord._build_data()
    entry = types.SimpleNamespace(runtime_data=coord)

    switches, selects, numbers, buttons, times = [], [], [], [], []
    asyncio.run(component["switch"].async_setup_entry(None, entry, switches.extend))
    asyncio.run(component["select"].async_setup_entry(None, entry, selects.extend))
    asyncio.run(component["number"].async_setup_entry(None, entry, numbers.extend))
    asyncio.run(component["button"].async_setup_entry(None, entry, buttons.extend))
    asyncio.run(component["time"].async_setup_entry(None, entry, times.extend))

    assert all(getattr(s, "_arm_bit", None) is None for s in switches)
    day_cls = component["switch"].DreameWetDryScheduleDaySwitch
    assert all(not isinstance(s, day_cls) for s in switches)
    assert all(s._key not in {(1, 77), (26, 3)} for s in selects)
    assert [n._key for n in numbers] == [(1, 14)]
    assert times == []
    assert {b._command for b in buttons} == {
        "resume_self_clean",
        "reset_front_brush",
        "reset_filter",
    }

    # Last cleaning sensor is available (None / unknown) when sessions list is empty
    coord.h15_clean_stats = {"sessions": [], "sessions_week": 0}
    last_sensor = component["sensor"].DreameH15LastSessionSensor(coord)
    assert last_sensor.available is True
    assert last_sensor.native_value is None

    # Temporary -1 values on restart NEVER delete existing T16 entities once schema == 1
    reg_entries = [
        types.SimpleNamespace(
            entity_id="switch.user_customized_detergent",
            domain="switch",
            unique_id="dev1_h15_setting_1_4",
            disabled_by=None,
        ),
    ]
    module, hass, cfg_entry, _created, _, removed = _run_t16_setup(
        component,
        monkeypatch,
        model="dreame.hold.w2625l",
        entries=reg_entries,
        entry_data={"_profile_schema": 1, "_t16_entity_schema": 1},
        initial_props={(1, 4): -1, (7, 7): -1},
        module_name="t16_no_repeat_cleanup",
    )
    assert asyncio.run(module.async_setup_entry(hass, cfg_entry)) is True
    assert cfg_entry.data["_t16_entity_schema"] == 1
    assert removed == []
    assert len(reg_entries) == 1


def test_t16_self_cleaning_and_drying_switches_plus_resume_button(component):
    coord = _make_t16_coordinator(component)
    coord._start_background = lambda coro, _name: coro.close()
    coord.props.update({(1, 28): 7, (1, 8): 4, (1, 10): 3, (3, 1): 100, (4, 2): 0})
    coord.data = coord._build_data()

    clean_sw = component["switch"].DreameT16TaskSwitch(
        coord, "self_clean", "mdi:water-sync"
    )
    dry_sw = component["switch"].DreameT16TaskSwitch(
        coord, "drying", "mdi:hair-dryer"
    )
    resume_btn = component["button"].DreameWetDryCommandButton(
        coord, "resume_self_clean", {"name": "Resume self-cleaning", "icon": "mdi:play"}
    )
    # Verify _set_task calls async_write_ha_state instead of resetting coordinator poll
    ha_state_writes = []
    clean_sw.hass = object()
    clean_sw.async_write_ha_state = lambda: ha_state_writes.append(clean_sw.is_on)

    assert clean_sw.is_on is False
    assert dry_sw.is_on is False
    assert resume_btn.available is False

    # 1. Turning Self-cleaning ON from Sleeping (7) sends start_self_clean {(1, 1): 4}
    asyncio.run(clean_sw.async_turn_on())
    assert coord.api.set_h15_properties.call_args.args[1] == {(1, 1): 4}
    assert clean_sw.is_on is True
    assert ha_state_writes == [True]
    assert clean_sw._optimistic_timer is not None

    # Active expiry clears optimistic state and writes HA state
    clean_sw._expire_optimistic()
    assert clean_sw.is_on is False
    assert ha_state_writes[-1] is False

    # 2. MQTT pushes active steam self-cleaning (49) -> switch is ON
    coord._apply_mqtt_state({(1, 28): 49})
    assert clean_sw.is_on is True
    assert resume_btn.available is False

    # 3. Hardware button pauses self-cleaning (50 = Self-cleaning paused):
    # switch stays ON (so user can toggle OFF to stop!), and Resume button becomes available!
    coord._apply_mqtt_state({(1, 28): 50})
    assert clean_sw.is_on is True
    assert clean_sw.extra_state_attributes["paused"] is True
    assert resume_btn.available is True

    # 4. Pressing Resume button sends resume_self_clean {(1, 1): 1}
    asyncio.run(resume_btn.async_press())
    assert coord.api.set_h15_properties.call_args.args[1] == {(1, 1): 1}

    # 5. Stopping directly from paused state (50) via switch OFF sends stop_self_clean {(1, 1): 0}!
    asyncio.run(clean_sw.async_turn_off())
    assert coord.api.set_h15_properties.call_args.args[1] == {(1, 1): 0}
    assert clean_sw.is_on is False
    coord._apply_mqtt_state({(1, 28): 4})
    assert clean_sw.is_on is False

    # 6. Drying switch: start {(1, 2): 4}, stays ON when paused (12) so OFF stops {(1, 2): 0}
    asyncio.run(dry_sw.async_turn_on())
    assert coord.api.set_h15_properties.call_args.args[1] == {(1, 2): 4}
    assert dry_sw.is_on is True
    dry_sw._cancel_optimistic()
    coord._apply_mqtt_state({(1, 28): 12})
    assert dry_sw.is_on is True
    assert dry_sw.extra_state_attributes["paused"] is True
    asyncio.run(dry_sw.async_turn_off())
    assert coord.api.set_h15_properties.call_args.args[1] == {(1, 2): 0}
    assert dry_sw.is_on is False


def test_t16_switches_do_not_bounce_on_intermediate_states_or_stale_scans(
    component, monkeypatch
):
    from custom_components.dreame_wet_dry_vacuum.api import DreameAPI

    # 1. API accepts async MIoT row code=1, outer timeout 80001, and single-prop code=0/null
    class _Resp:
        def __init__(self, payload):
            self.status = 200
            self._payload = payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self, content_type=None):
            return self._payload

    class _Sess:
        def __init__(self, reply):
            self.reply = reply
            self.closed = False

        def post(self, url, **kw):
            if "oauth/token" in url:
                return _Resp({"access_token": "t", "uid": "u", "expires_in": 3600})
            return _Resp(self.reply)

    for accepted_reply in (
        {"code": 0, "data": {"code": 0, "result": [{"siid": 1, "piid": 1, "code": 1}]}},
        {"code": 0, "data": None},
        {"code": 0, "data": {"code": 80001}},
    ):
        api = DreameAPI("u", "p", country="CH", session=_Sess(accepted_reply))
        assert asyncio.run(api.set_h15_properties("did", {(1, 1): 4})) is True

    # 2. Intermediate wake-up state (7 -> 4 -> 23) does NOT bounce Drying switch OFF
    coord = _make_t16_coordinator(component)
    coord._start_background = lambda coro, _name: coro.close()
    coord.props.update({(1, 28): 7, (1, 10): 1, (3, 1): 100, (4, 2): 0})
    coord.data = coord._build_data()
    dry_sw = component["switch"].DreameT16TaskSwitch(
        coord, "drying", "mdi:hair-dryer"
    )
    asyncio.run(dry_sw.async_turn_on())
    assert dry_sw.is_on is True
    # Dock wakes from sleep (7 -> 4 Charging) before blower enters 23 (Drying)
    coord._apply_mqtt_state({(1, 28): 4})
    assert dry_sw.is_on is True
    # Blower enters 23 -> cancels optimistic, stays ON from real telemetry
    coord._apply_mqtt_state({(1, 28): 23})
    assert dry_sw.is_on is True
    assert dry_sw._optimistic is None

    # 3. Stale in-flight scan & lagging iotstatus cache NEVER revert stopped Self-cleaning
    clean_sw = component["switch"].DreameT16TaskSwitch(
        coord, "self_clean", "mdi:water-sync"
    )
    coord._apply_mqtt_state({(1, 28): 49})
    assert clean_sw.is_on is True
    stale_start_seq = coord._prop_seq

    # User stops self-cleaning -> physical unit stops and MQTT pushes 4 (Charging)
    asyncio.run(clean_sw.async_turn_off())
    coord._apply_mqtt_state({(1, 28): 4})
    assert clean_sw.is_on is False

    # Slow scan that started at stale_start_seq finishes with old 1.28=49 -> ignored!
    coord._apply_h15_values({"1.28": 49, "16.1": 3}, min_seq=stale_start_seq)
    coord.data = coord._build_data()
    assert coord.props[(1, 28)] == 4
    assert coord.props[(16, 1)] == 3
    assert clean_sw.is_on is False

    # Lagging iotstatus HTTP cache poll while MQTT is connected -> ignored for 1.28!
    coord.mqtt = types.SimpleNamespace(connected=True)
    coord._apply_h15_values({"1.28": 49}, from_cache=True)
    coord.data = coord._build_data()
    assert coord.props[(1, 28)] == 4
    assert clean_sw.is_on is False

    # 4. Unconfirmed cloud reply does NOT raise if device actually entered self-cleaning
    async def noop_sleep(_s):
        return None

    monkeypatch.setattr(component["coordinator"].asyncio, "sleep", noop_sleep)
    coord.api.set_h15_properties = AsyncMock(return_value=False)
    coord.api.get_properties = AsyncMock(
        side_effect=[
            [{"siid": 1, "piid": 28, "code": 0, "value": 4}],
            [{"siid": 1, "piid": 28, "code": 0, "value": 49}],
        ]
    )
    asyncio.run(clean_sw.async_turn_on())
    assert clean_sw.is_on is True


def test_t16_german_translations_cover_every_entity_and_h15_stays_untouched(component):
    import json

    de_entity = json.loads(
        (
            Path(component["coordinator"].__file__).parent
            / "translations"
            / "de.json"
        ).read_text(encoding="utf-8")
    )["entity"]

    coord = _make_t16_coordinator(component)
    coord.props.update({(1, 76): 47700, (1, 77): 100})
    coord.data = coord._build_data()
    entry = types.SimpleNamespace(runtime_data=coord)

    for platform in (
        "sensor",
        "binary_sensor",
        "switch",
        "number",
        "select",
        "button",
        "time",
        "update",
    ):
        entities = []
        asyncio.run(component[platform].async_setup_entry(None, entry, entities.extend))
        assert entities, platform
        for entity in entities:
            tkey = getattr(entity, "_attr_translation_key", None)
            assert tkey, f"{platform}: missing _attr_translation_key on {entity!r}"
            assert "_attr_name" not in entity.__dict__, f"{platform}.{tkey} sets _attr_name"
            assert de_entity[platform][tkey]["name"], f"Missing German name for {platform}.{tkey}"
            if platform == "select":
                states = de_entity["select"][tkey]["state"]
                for opt in entity.options:
                    assert states[opt], f"Missing German state for select.{tkey}.{opt}"

    assert de_entity["select"]["t16_cleaning_mode"]["state"] == {
        "eco": "Öko-Modus",
        "turbo": "Turbomodus",
        "wood_floor": "Holzpflege-Modus",
        "personalized": "Personalisierter Modus",
        # H15 Pro FoamWash only.
        "quiet": "Leiser Modus",
    }
    assert de_entity["select"]["t16_water_level"]["state"]["high"] == "Nass"
    assert (
        de_entity["select"]["t16_detergent_ratio"]["state"]["gentle"]
        == "Sanfte Konzentration"
    )
    assert (
        de_entity["sensor"]["t16_work_state"]["state"]["steam_self_cleaning"]
        == "Selbstreinigung mit Dampf läuft"
    )

    # H15 Pro Heat entities stay completely untouched (English _attr_name & options)
    h15 = component["coordinator"].DreameWetDryCoordinator(
        object(),
        object(),
        coord.api,
        "h15-dev",
        {"did": "h15-dev", "model": "dreame.hold.w2449e"},
    )
    h15.props.update({(1, 10): 3, (1, 28): 4, (1, 77): 0})
    h15.data = h15._build_data()
    h15_sel = component["select"].DreameH15Select(h15, (1, 10))
    assert h15_sel._attr_name == "Drying mode"
    assert h15_sel.options == ["High-Speed", "Super-Speed"]
    h15_state = component["sensor"].DreameH15PropertySensor(h15, (1, 28))
    assert h15_state._attr_name == "Work state"
    assert h15_state.native_value == "Charging"


# ---------------------------------------------------------------------------
# T16 family and per-model tables
# ---------------------------------------------------------------------------


def test_profiles_carry_their_own_settings_tables(component):
    models = component["models"]
    with_tables = {
        key: profile.settings
        for key, profile in models.PROFILES_BY_KEY.items()
        if profile.settings is not None
    }
    # The write plans look the tables up by profile key: both must agree.
    assert with_tables == models.PRO_HEAT_TABLES
    assert {key for key, p in models.PROFILES_BY_KEY.items() if p.is_t16} == {
        "t16_pro_heat",
        "t16_pro_steam",
    }


def test_t16_family_member_uses_its_own_tables(component, monkeypatch):
    """Another T16 model shares the T16 entities but not the T16 Pro Heat options."""
    models = component["models"]
    base = models.PRO_HEAT_TABLES["t16_pro_heat"]
    tables = dataclasses.replace(
        base,
        name="T16 Test",
        select_settings={
            **base.select_settings,
            (16, 7): {3: "Turbo Mode", 4: "Personalized Mode"},
        },
        select_options={
            **base.select_options,
            (16, 7): {3: "turbo", 4: "personalized"},
        },
        cleaning_presets={},
    )
    monkeypatch.setitem(models.PRO_HEAT_TABLES, "t16_test", tables)
    profile = dataclasses.replace(
        models.T16_PRO_HEAT, key="t16_test", name="T16 Test", settings=tables
    )
    source = _make_t16_coordinator(component)
    coord = component["coordinator"].DreameWetDryCoordinator(
        object(),
        object(),
        source.api,
        "t16-test",
        {"did": "t16-test", "model": "dreame.hold.test"},
        profile,
    )
    coord.props.update(source.props)
    coord.props[(16, 1)] = 1
    coord.data = coord._build_data()
    assert coord.is_t16 is True

    mode = component["select"].DreameH15Select(coord, (16, 7))
    assert mode._attr_translation_key == "t16_cleaning_mode"
    assert mode.options == ["turbo", "personalized"]
    assert mode.extra_state_attributes["write_source"] == "Dreamehome T16 Test app"
    # No preset for this model: suction and water keep their current values.
    asyncio.run(mode.async_select_option("turbo"))
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (16, 7): 3,
        (16, 1): 1,
        (16, 2): 2,
        (16, 6): 1,
    }
    sensor = component["sensor"].DreameH15PropertySensor(coord, (16, 7))
    assert sensor.native_value == "Turbo Mode"
    assert "t16" in build_diagnostics(coord, {})

    # The T16 Pro Heat keeps its own options and still refuses this value.
    heat = component["select"].DreameH15Select(source, (16, 7))
    assert heat.options == ["eco", "wood_floor", "personalized"]
    with pytest.raises(ValueError, match="Unsupported"):
        build_h15_write_plan((16, 7), 3, source.props, profile_key="t16_pro_heat")


# ---------------------------------------------------------------------------
# Unreported companion values are left out, never guessed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing", [{}, {(16, 1): None, (16, 2): None}, {(16, 1): -1, (16, 2): "-1"}])
@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ((16, 1), 3, {(16, 1): 3, (16, 7): 4, (16, 6): 1}),
        ((16, 2), 3, {(16, 2): 3, (16, 7): 4, (16, 6): 1}),
        # Eco sets both values itself, Wood Floor Care only the water level.
        ((16, 7), 1, {(16, 7): 1, (16, 1): 1, (16, 2): 2, (16, 6): 1}),
        ((16, 7), 8, {(16, 7): 8, (16, 2): 2, (16, 6): 1}),
        ((16, 7), 4, {(16, 7): 4, (16, 6): 1}),
    ],
)
def test_t16_unreported_suction_and_water_are_not_written(missing, key, value, expected):
    assert build_h15_write_plan(key, value, missing, profile_key="t16_pro_heat") == expected


def test_t16_reported_suction_and_water_are_kept():
    # Changing only the water level keeps Strong suction, and the reverse.
    assert build_h15_write_plan(
        (16, 2), 3, {(16, 1): 3}, profile_key="t16_pro_heat"
    ) == {(16, 1): 3, (16, 2): 3, (16, 7): 4, (16, 6): 1}
    assert build_h15_write_plan(
        (16, 1), 1, {(16, 2): 3}, profile_key="t16_pro_heat"
    ) == {(16, 1): 1, (16, 2): 3, (16, 7): 4, (16, 6): 1}


@pytest.mark.parametrize(("key", "props"), [((16, 1), {(16, 2): 9}), ((16, 2), {(16, 1): 9})])
def test_t16_unknown_reported_level_is_still_refused(key, props):
    with pytest.raises(ValueError, match="Refresh current T16"):
        build_h15_write_plan(key, 3, props, profile_key="t16_pro_heat")


@pytest.mark.parametrize("mode", [None, -1, "-1"])
def test_t16_drying_change_does_not_guess_the_self_cleaning_mode(mode):
    props = {(1, 8): mode, (1, 81): mode, (1, 75): mode}
    drying = {(1, 10): 3, (1, 82): 3, (1, 83): 3}
    for key in ((1, 10), (1, 82)):
        assert build_h15_write_plan(key, 3, props, profile_key="t16_pro_heat") == drying
    assert build_h15_write_plan((1, 83), 3, props, profile_key="t16_pro_heat") == {(1, 83): 3}


def test_t16_asleep_change_leaves_the_unreported_settings_unknown(component):
    """The read before the write gets no answer: only the choice is written."""
    coord = _make_t16_coordinator(component)
    for key in ((1, 8), (16, 1), (16, 2)):
        coord.props.pop(key)
    coord.data = coord._build_data()

    water = component["select"].DreameH15Select(coord, (16, 2))
    asyncio.run(water.async_select_option("high"))
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (16, 2): 3, (16, 7): 4, (16, 6): 1,
    }
    drying = component["select"].DreameH15Select(coord, (1, 10))
    asyncio.run(drying.async_select_option("high_speed"))
    assert coord.api.set_h15_properties.call_args.args[1] == {
        (1, 10): 1, (1, 82): 1, (1, 83): 1,
    }
    assert (16, 1) not in coord.props
    assert (1, 8) not in coord.props
