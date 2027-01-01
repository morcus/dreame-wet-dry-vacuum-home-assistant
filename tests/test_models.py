"""Tests for per-model profiles, generic read-only mode, migration, and options."""
import asyncio
import dataclasses
import importlib
import logging
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

import pytest


def _load_init_module(component, monkeypatch, module_name="profile_setup_test"):
    registry = types.SimpleNamespace(
        async_update_entity=lambda *a, **k: None,
        async_remove=lambda *a: None,
    )
    adapter = types.ModuleType("homeassistant.helpers.entity_registry")
    adapter.async_get = lambda hass: registry
    adapter.async_entries_for_config_entry = lambda reg, entry_id: []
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
    return module


# ---------------------------------------------------------------------------
# Profile resolution & metadata
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "expected_key"),
    [
        ("dreame.hold.w2306e", "h14_pro"),
        ("DREAME.HOLD.W2306E", "h14_pro"),
        ("dreame.hold.w2306f", "h14_pro"),
        ("DREAME.HOLD.W2306F", "h14_pro"),
        ("dreame.hold.w2306g", "generic"),
        ("dreame.hold.w2318b", "h14_dual"),
        ("DREAME.HOLD.W2318B", "h14_dual"),
        ("dreame.hold.w2318e", "h14_dual"),
        ("DREAME.HOLD.W2318E", "h14_dual"),
        ("dreame.hold.w2449e", "h15_pro_heat"),
        ("dreame.hold.w2449g", "h15_pro_heat"),
        ("dreame.hold.w2449n", "h15_pro_heat"),
        ("DREAME.HOLD.W2449E", "h15_pro_heat"),
        ("DREAME.HOLD.W2449G", "h15_pro_heat"),
        ("dreame.hold.w2448e", "h15_pro"),
        ("DREAME.HOLD.W2448E", "h15_pro"),
        ("dreame.hold.w2448g", "generic"),
        ("dreame.hold.w2506", "h15_mix"),
        ("DREAME.HOLD.W2506F", "h15_mix"),
        ("dreame.hold.w2506x", "generic"),
        ("dreame.hold.w2515e", "h15_foamwash"),
        ("dreame.hold.w2625l", "t16_pro_heat"),
        ("DREAME.HOLD.W2625L", "t16_pro_heat"),
        ("dreame.hold.w2619e", "t16_pro_steam"),
        ("dreame.hold.w2619g", "generic"),
        ("dreame.hold.w2625a", "generic"),
        ("dreame.hold.hhr58a", "generic"),
        ("dreame.hold.w9999x", "generic"),
        ("", "generic"),
        (None, "generic"),
    ],
)
def test_get_profile_resolves_models(component, model, expected_key):
    models = component["models"]
    assert models.get_profile(model).key == expected_key


@pytest.mark.parametrize(
    "override",
    [
        "h14_pro",
        "h14_dual",
        "h15_pro_heat",
        "h15_pro",
        "h15_mix",
        "h15_foamwash",
        "t16_pro_heat",
        "t16_pro_steam",
        "generic",
    ],
)
def test_get_profile_override_wins_over_model(component, override):
    models = component["models"]
    assert models.get_profile("dreame.hold.w2306e", override=override).key == override
    assert models.get_profile("dreame.hold.w9999x", override=override).key == override


@pytest.mark.parametrize("override", [None, "auto", "unknown_profile", ""])
def test_get_profile_ignores_auto_none_or_unknown_override(component, override):
    models = component["models"]
    assert models.get_profile("dreame.hold.w2306e", override=override) == models.H14_PRO
    assert (
        models.get_profile("dreame.hold.w2449e", override=override)
        == models.H15_PRO_HEAT
    )
    assert models.get_profile("dreame.hold.w9999x", override=override) == models.GENERIC


def test_profile_flags_and_platforms(component):
    models = component["models"]
    platform = sys.modules["homeassistant.const"].Platform

    assert models.GENERIC.tested is False
    assert models.GENERIC.writable is False
    assert models.GENERIC.platforms == (platform.SENSOR, platform.BINARY_SENSOR)

    assert models.H14_PRO.tested is True
    assert models.H14_PRO.writable is True
    assert platform.UPDATE not in models.H14_PRO.platforms
    assert set(models.H14_PRO.platforms) == {
        platform.SENSOR,
        platform.BINARY_SENSOR,
        platform.SWITCH,
        platform.NUMBER,
        platform.SELECT,
        platform.BUTTON,
        platform.TIME,
    }

    assert models.H14_DUAL.tested is True
    assert models.H14_DUAL.writable is True
    assert models.H14_DUAL.platforms == models.H14_PRO.platforms

    assert models.H15_PRO_HEAT.tested is True
    assert models.H15_PRO_HEAT.writable is True
    assert platform.UPDATE in models.H15_PRO_HEAT.platforms

    assert models.T16_PRO_HEAT.tested is True
    assert models.T16_PRO_HEAT.writable is True
    assert models.T16_PRO_HEAT.platforms == (
        *models.H15_PRO_HEAT.platforms,
        platform.TIME,
    )


# ---------------------------------------------------------------------------
# Coordinator behaviour (generic vs H14)
# ---------------------------------------------------------------------------


def _make_poll_coordinator(component, model, profile):
    api = types.SimpleNamespace(
        get_device_snapshot=AsyncMock(return_value={"online": True, "battery": 75}),
        get_status_props=AsyncMock(return_value={"2.1": 4, "3.1": 75}),
        read_properties=AsyncMock(return_value={(1, 3): 1}),
        set_property=AsyncMock(return_value=True),
        set_h15_properties=AsyncMock(return_value=True),
        get_properties=AsyncMock(return_value=[]),
        access_token="tok",
    )
    coordinator = component["coordinator"].DreameWetDryCoordinator(
        object(),
        object(),
        api,
        "test-device",
        {"did": "test-device", "model": model},
        profile,
    )
    coordinator._initial_record_used = True
    # Collect background tasks instead of scheduling them on a real loop.
    coordinator.background = []
    coordinator._start_background = lambda coro, name: coordinator.background.append(coro)
    return coordinator, api


def test_generic_coordinator_poll_skips_direct_reads_and_blocks_writes(component):
    models = component["models"]
    coordinator, api = _make_poll_coordinator(
        component, "dreame.hold.w9999x", models.GENERIC
    )
    assert coordinator.is_generic is True
    assert coordinator.is_h15_pro_heat is False

    data = asyncio.run(coordinator._async_update_data())
    api.get_status_props.assert_awaited_once()
    api.read_properties.assert_not_awaited()
    assert coordinator.background == []
    assert data["2.1"] == 4
    assert data["3.1"] == 75
    assert data["status_group"] == "charging"

    with pytest.raises(component["error"], match="read-only"):
        asyncio.run(coordinator.async_set_prop(1, 3, 1))
    with pytest.raises(component["error"], match="read-only"):
        asyncio.run(coordinator.async_set_h15_setting((1, 8), 2))
    with pytest.raises(component["error"], match="read-only"):
        asyncio.run(coordinator.async_set_h15_schedule_day(1, True))
    with pytest.raises(component["error"], match="read-only"):
        asyncio.run(coordinator.async_send_h15_command("start_self_clean"))

    api.set_property.assert_not_awaited()
    api.set_h15_properties.assert_not_awaited()
    api.get_properties.assert_not_awaited()


def test_h14_coordinator_poll_still_calls_read_properties(component):
    models = component["models"]
    coordinator, api = _make_poll_coordinator(
        component, "dreame.hold.w2306e", models.H14_PRO
    )
    assert coordinator.is_generic is False
    assert coordinator.is_h15_pro_heat is False

    asyncio.run(coordinator._async_update_data())
    api.get_status_props.assert_awaited_once()
    assert len(coordinator.background) == 1
    asyncio.run(coordinator.background.pop())
    api.read_properties.assert_awaited_once()
    assert coordinator.data["1.3"] == 1


# ---------------------------------------------------------------------------
# Generic platforms
# ---------------------------------------------------------------------------


def test_generic_platforms_expose_only_status_battery_online_and_charging(component):
    models = component["models"]
    coordinator, _ = _make_poll_coordinator(
        component, "dreame.hold.w9999x", models.GENERIC
    )
    coordinator.props.update({(2, 1): 4, (3, 1): 88, (1, 54): 10, (6, 7): 2000})
    coordinator.data = coordinator._build_data()
    entry = types.SimpleNamespace(runtime_data=coordinator)

    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, entry, sensors.extend))
    assert [s._key for s in sensors] == [(2, 1), (3, 1)]
    assert all(isinstance(s, component["sensor"].DreameWetDrySensor) for s in sensors)

    # Late MQTT properties outside (2, 1) / (3, 1) must not add entities.
    coordinator.new_prop_callback({(1, 54), (4, 1), (6, 7)})
    assert len(sensors) == 2

    binaries = []
    asyncio.run(
        component["binary_sensor"].async_setup_entry(None, entry, binaries.extend)
    )
    assert [b._key for b in binaries] == ["online", "charging"]

    # Defense-in-depth guards on writable platforms create no entities.
    for platform in ("switch", "number", "select", "button", "time"):
        entities = []
        asyncio.run(
            component[platform].async_setup_entry(None, entry, entities.extend)
        )
        assert entities == [], platform


# ---------------------------------------------------------------------------
# H14 Dual (dreame.hold.w2318b)
# ---------------------------------------------------------------------------

# Properties reported by a real H14 Dual (fw 2.1.8_1022) in a diagnostics export.
_H14_DUAL_PROPS = {
    (1, 7): 1, (1, 10): 2, (1, 28): 25, (1, 29): 0, (1, 30): 36,
    (1, 47): 1796642506, (1, 49): 1, (1, 53): 10, (1, 54): 2, (1, 56): 3600,
    (1, 64): 414, (1, 67): 2, (1, 68): 99, (1, 69): 299, (2, 1): 25, (3, 1): 79,
    (4, 3): 0, (6, 7): 3589, (7, 7): 3589, (16, 1): 2, (16, 2): 2, (17, 8): 0,
    (19, 3): 3592,
}


def test_h14_dual_gets_h14_entities_and_back_roller(component):
    models = component["models"]
    const = importlib.import_module("custom_components.dreame_wet_dry_vacuum.const")
    coordinator, _ = _make_poll_coordinator(
        component, "dreame.hold.w2318b", models.H14_DUAL
    )
    coordinator.props.update(_H14_DUAL_PROPS)
    coordinator.data = coordinator._build_data()
    entry = types.SimpleNamespace(runtime_data=coordinator)

    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, entry, sensors.extend))
    prop_keys = {s._key for s in sensors if hasattr(s, "_key")}
    assert prop_keys == set(const.KNOWN_MQTT_PROPS)
    # Every reported read-only H14 property has a sensor.
    reported = {k for k in _H14_DUAL_PROPS if k in const.KNOWN_MQTT_PROPS}
    assert reported <= prop_keys
    consumables = [
        s for s in sensors
        if isinstance(s, component["sensor"].DreameWetDryConsumableSensor)
    ]
    assert {c._attr_translation_key for c in consumables} == {
        "consumable_front_brush",
        "consumable_back_brush",
        "consumable_filter",
    }

    binaries = []
    asyncio.run(
        component["binary_sensor"].async_setup_entry(None, entry, binaries.extend)
    )
    assert len(binaries) == 2 + len(const.KNOWN_BINARY_PROPS) + len(
        const.ALERT_BINARY_SENSORS
    )

    for platform in ("switch", "number", "select", "button", "time"):
        entities = []
        asyncio.run(
            component[platform].async_setup_entry(None, entry, entities.extend)
        )
        assert entities, platform


def test_h14_dual_poll_reads_settings_from_device(component):
    models = component["models"]
    coordinator, api = _make_poll_coordinator(
        component, "dreame.hold.w2318b", models.H14_DUAL
    )
    assert coordinator.is_generic is False
    assert coordinator.is_h15_pro_heat is False

    asyncio.run(coordinator._async_update_data())
    api.get_status_props.assert_awaited_once()
    assert len(coordinator.background) == 1
    asyncio.run(coordinator.background.pop())
    api.read_properties.assert_awaited_once()


def test_poll_keys_include_back_roller_remaining_life(component):
    assert "7.7" in component["coordinator"]._POLL_KEYS


def test_h14_pro_still_skips_back_roller(component):
    models = component["models"]
    coordinator, _ = _make_poll_coordinator(
        component, "dreame.hold.w2306e", models.H14_PRO
    )
    coordinator.props.update(_H14_DUAL_PROPS)
    coordinator.data = coordinator._build_data()
    entry = types.SimpleNamespace(runtime_data=coordinator)
    sensors = []
    asyncio.run(component["sensor"].async_setup_entry(None, entry, sensors.extend))
    keys = {getattr(s, "_attr_translation_key", None) for s in sensors}
    assert "consumable_back_brush" not in keys


# ---------------------------------------------------------------------------
# Upgrade migration, warnings, reload listener, unload
# ---------------------------------------------------------------------------


def _run_setup(
    component,
    monkeypatch,
    *,
    model,
    data,
    options,
    module_name,
    bind_domain=None,
):
    module = _load_init_module(component, monkeypatch, module_name=module_name)

    record = {"did": "test-device", "model": model}
    if bind_domain is not None:
        record["bindDomain"] = bind_domain
    bind_domains_seen = []
    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(return_value=[record]),
        get_device_record=AsyncMock(),
        set_bind_domain=bind_domains_seen.append,
        bind_domains_seen=bind_domains_seen,
    )
    monkeypatch.setattr(module, "DreameAPI", lambda **kwargs: api)

    created = []
    real_cls = module.DreameWetDryCoordinator

    def fake_coordinator(hass, entry, api_obj, device_id, device_info, profile):
        coord = real_cls(hass, entry, api_obj, device_id, device_info, profile)
        coord.async_config_entry_first_refresh = AsyncMock()
        coord.start_polling = lambda: None
        coord.stop_polling = lambda: None
        coord.start_mqtt = lambda: None
        created.append(coord)
        return coord

    monkeypatch.setattr(module, "DreameWetDryCoordinator", fake_coordinator)

    async def executor(func, *args):
        return func(*args)

    update_listeners = []
    reload_calls = []

    def update_entry(entry_obj, *, data=None, options=None):
        if data is not None:
            entry_obj.data = data
        if options is not None:
            entry_obj.options = options
        reload_calls.extend(update_listeners)

    entry = types.SimpleNamespace(
        entry_id="entry-1",
        data={
            "username": "user",
            "password": "pw",
            "country": "DE",
            "region": "eu",
            "device_id": "test-device",
            "_vacuum_entity_removed": 1,
            **data,
        },
        options=dict(options),
        async_on_unload=lambda unsub: None,
        add_update_listener=lambda fn: update_listeners.append(fn) or (lambda: None),
    )

    forward_mock = AsyncMock()
    unload_mock = AsyncMock(return_value=True)
    reload_mock = AsyncMock()
    hass = types.SimpleNamespace(
        config=types.SimpleNamespace(country="DE"),
        async_add_executor_job=executor,
        bus=types.SimpleNamespace(async_listen_once=lambda *a: None),
        config_entries=types.SimpleNamespace(
            async_update_entry=update_entry,
            async_forward_entry_setups=forward_mock,
            async_unload_platforms=unload_mock,
            async_reload=reload_mock,
        ),
    )

    assert asyncio.run(module.async_setup_entry(hass, entry)) is True
    return module, hass, entry, created[0], forward_mock, unload_mock, update_listeners, reload_calls


def test_migration_unknown_legacy_entry_keeps_h14_pro(component, monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        _, _, entry, coord, forward_mock, _, listeners, reload_calls = _run_setup(
            component,
            monkeypatch,
            model="dreame.hold.w9999x",
            data={},
            options={},
            module_name="mig_unknown_legacy",
        )
    assert entry.data["_profile_schema"] == 1
    assert entry.options["profile"] == "h14_pro"
    assert coord.profile == component["models"].H14_PRO
    forward_mock.assert_awaited_once_with(entry, component["models"].H14_PRO.platforms)
    assert reload_calls == []  # migration happened before update listener
    assert len(listeners) == 1
    assert "keeps the H14 Pro profile" in caplog.text


def test_setup_entry_configures_api_bind_domain(component, monkeypatch):
    _, _, _, coord, _, _, _, _ = _run_setup(
        component,
        monkeypatch,
        model="dreame.hold.w2306e",
        data={"_profile_schema": 1},
        options={},
        module_name="setup_bind_domain",
        bind_domain="20001.mt.eu.iot.dreame.tech:19974",
    )
    assert coord.api.bind_domains_seen == ["20001.mt.eu.iot.dreame.tech:19974"]


def test_migration_known_legacy_entry_adds_no_profile_option(component, monkeypatch):
    _, _, entry, coord, _, _, _, _ = _run_setup(
        component,
        monkeypatch,
        model="dreame.hold.w2306e",
        data={},
        options={},
        module_name="mig_known_legacy",
    )
    assert entry.data["_profile_schema"] == 1
    assert "profile" not in entry.options
    assert coord.profile == component["models"].H14_PRO


def test_new_entry_with_schema_flag_and_unknown_model_uses_generic(
    component, monkeypatch, caplog
):
    with caplog.at_level(logging.WARNING):
        _, _, entry, coord, forward_mock, _, _, _ = _run_setup(
            component,
            monkeypatch,
            model="dreame.hold.w9999x",
            data={"_profile_schema": 1},
            options={},
            module_name="mig_new_generic",
        )
    assert "profile" not in entry.options
    assert coord.profile == component["models"].GENERIC
    forward_mock.assert_awaited_once_with(entry, component["models"].GENERIC.platforms)
    assert "not supported yet" in caplog.text


def test_migration_never_overwrites_existing_profile_option(component, monkeypatch):
    _, _, entry, coord, _, _, _, _ = _run_setup(
        component,
        monkeypatch,
        model="dreame.hold.w9999x",
        data={},
        options={"profile": "generic"},
        module_name="mig_existing_opt",
    )
    assert entry.data["_profile_schema"] == 1
    assert entry.options["profile"] == "generic"
    assert coord.profile == component["models"].GENERIC


@pytest.mark.parametrize(
    ("model", "options", "expected_key"),
    [
        ("dreame.hold.w9999x", {}, "generic"),
        ("dreame.hold.w2306e", {}, "h14_pro"),
        ("dreame.hold.w2449e", {}, "h15_pro_heat"),
        ("dreame.hold.w2506f", {}, "h15_mix"),
    ],
)
def test_unload_uses_profile_platforms_and_listener_reloads(
    component, monkeypatch, model, options, expected_key
):
    module, hass, entry, coord, _, unload_mock, listeners, _ = _run_setup(
        component,
        monkeypatch,
        model=model,
        data={
            "_profile_schema": 1,
            "_h15_entity_schema": 2,
            "_h15_controls_schema": 2,
            "_h15_layout_schema": 2,
        },
        options=options,
        module_name=f"unload_{expected_key}",
    )
    expected_profile = component["models"].PROFILES_BY_KEY[expected_key]
    assert coord.profile == expected_profile

    # A data-only update (e.g. re-authentication) reloads by itself: the
    # listener must not start a second reload.
    asyncio.run(listeners[0](hass, entry))
    hass.config_entries.async_reload.assert_not_awaited()

    # Changing the profile option reloads the entry.
    entry.options = {**entry.options, "profile": "generic" if expected_key != "generic" else "h14_pro"}
    asyncio.run(listeners[0](hass, entry))
    hass.config_entries.async_reload.assert_awaited_once_with(entry.entry_id)

    assert asyncio.run(module.async_unload_entry(hass, entry)) is True
    unload_mock.assert_awaited_once_with(entry, expected_profile.platforms)
    assert coord.stopping is True


# ---------------------------------------------------------------------------
# Config flow & options flow
# ---------------------------------------------------------------------------


def test_config_flow_marks_new_entry_with_profile_schema(config_flow_module):
    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.hass = types.SimpleNamespace(config=types.SimpleNamespace(country="FR"))
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = lambda: None
    flow._async_abort_entries_match = lambda data: None
    api = types.SimpleNamespace(
        login=AsyncMock(),
        get_devices=AsyncMock(
            return_value=[{"did": "dev-42", "model": "dreame.hold.w9999x"}]
        ),
    )
    flow._api = lambda *args: api

    result = asyncio.run(
        flow.async_step_user(
            {"username": "u@example.com", "password": "pw", "region": "auto"}
        )
    )
    assert result["data"]["_profile_schema"] == 1


_ROBOT = {"did": "robot", "model": "dreame.vacuum.r2416a"}
_H14 = {"did": "h14", "model": "dreame.hold.w2306f"}
_NEW_STICK = {"did": "new", "model": "DREAME.HOLD.W9999X"}


def _run_user_step(config_flow_module, devices):
    flow = config_flow_module.DreameWetDryConfigFlow()
    flow.hass = types.SimpleNamespace(config=types.SimpleNamespace(country="FR"))
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = lambda: None
    flow._async_abort_entries_match = lambda data: None
    api = types.SimpleNamespace(
        login=AsyncMock(), get_devices=AsyncMock(return_value=devices)
    )
    flow._api = lambda *args: api
    result = asyncio.run(
        flow.async_step_user(
            {"username": "u@example.com", "password": "pw", "region": "auto"}
        )
    )
    return flow, result


def test_config_flow_skips_other_dreame_devices(config_flow_module):
    # A single wet & dry vacuum is added directly, even next to a robot.
    _, result = _run_user_step(config_flow_module, [_ROBOT, _H14])
    assert result["data"]["device_id"] == "h14"


def test_config_flow_offers_every_wet_dry_model(config_flow_module):
    # A model without a profile yet is offered too (read-only generic profile).
    flow, result = _run_user_step(config_flow_module, [_H14, _ROBOT, _NEW_STICK])
    assert result["step_id"] == "device"
    assert [device["did"] for device in flow._devices] == ["h14", "new"]


@pytest.mark.parametrize("devices", [[], [_ROBOT], [{"did": "x"}], [{"did": "x", "model": None}]])
def test_config_flow_reports_an_account_without_wet_dry_vacuum(
    config_flow_module, devices
):
    _, result = _run_user_step(config_flow_module, devices)
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "no_devices"}


def test_options_flow_lists_all_profiles_and_saves_choice(config_flow_module):
    entry = types.SimpleNamespace(options={})
    options_flow = config_flow_module.DreameWetDryConfigFlow.async_get_options_flow(
        entry
    )
    assert isinstance(options_flow, config_flow_module.DreameWetDryOptionsFlow)
    options_flow.config_entry = entry

    form = asyncio.run(options_flow.async_step_init())
    assert form["step_id"] == "init"
    schema = form["data_schema"].schema
    profile_key = next(iter(schema))
    assert str(profile_key) == "profile"
    assert profile_key.default() == "auto"

    selector = schema[profile_key]
    assert selector.config.options == [
        "auto",
        "h14_pro",
        "h14_dual",
        "h15_pro_heat",
        "h15_pro",
        "h15_mix",
        "h15_foamwash",
        "t16_pro_heat",
        "t16_pro_steam",
        "generic",
    ]
    assert selector.config.translation_key == "profile"

    # Existing option is reflected as default.
    entry.options = {"profile": "h14_pro"}
    form_with_opt = asyncio.run(options_flow.async_step_init())
    assert next(iter(form_with_opt["data_schema"].schema)).default() == "h14_pro"

    # Submitting a choice persists it.
    saved = asyncio.run(options_flow.async_step_init({"profile": "h15_pro_heat"}))
    assert saved["data"] == {"profile": "h15_pro_heat"}


@pytest.mark.parametrize("step", ["setup", "setup_without_country", "reauth", "reconfigure"])
def test_config_flow_hides_the_password_while_typing(config_flow_module, step):
    schema = {
        "setup": config_flow_module._user_schema("FR"),
        "setup_without_country": config_flow_module._user_schema(None),
        "reauth": config_flow_module.STEP_REAUTH_SCHEMA,
        "reconfigure": config_flow_module._reconfigure_schema({"username": "u"}, "FR"),
    }[step]
    assert schema.schema["password"].config.type == "password"


@pytest.mark.parametrize(
    ("saved", "region", "country"),
    [
        ({"region": "eu", "country": "DE"}, "eu", "DE"),
        # A server that no longer exists, or a missing value, from an old version.
        ({"region": "tw", "country": "TW"}, "auto", "TW"),
        ({"country": ""}, "auto", "FR"),
    ],
)
def test_reconfigure_form_starts_from_the_saved_connection(
    config_flow_module, saved, region, country
):
    schema = config_flow_module._reconfigure_schema(
        {"username": "u", "password": "secret", **saved}, "FR"
    ).schema
    fields = {str(key): key for key in schema}
    assert fields["username"].default() == "u"
    assert fields["region"].default() == region
    assert fields["country"].default() == country
    # The saved password is never shown again.
    assert "secret" not in repr([key.default for key in schema])


def test_w2449n_variant_only_changes_two_settings(component) -> None:
    models = component["models"]
    base = models.H15_PRO_HEAT
    variant = models.get_profile("dreame.hold.w2449n")
    # Also when the user chose the H15 Pro Heat profile by hand.
    assert models.get_profile("DREAME.HOLD.W2449N", "h15_pro_heat") is variant
    changed = [f.name for f in dataclasses.fields(base) if getattr(base, f.name) != getattr(variant, f.name)]
    # Experimental until its last settings are confirmed.
    assert changed == ["tested", "settings"]
    settings = [
        f.name for f in dataclasses.fields(base.settings)
        if getattr(base.settings, f.name) != getattr(variant.settings, f.name)
    ]
    assert sorted(settings) == ["control_keys", "primary_select_keys", "select_settings"]
    assert {
        key for key, options in base.settings.select_settings.items()
        if variant.settings.select_settings.get(key) != options
    } == {(1, 17), (1, 67)}
    for name in ("control_keys", "primary_select_keys"):
        assert getattr(base.settings, name) - getattr(variant.settings, name) == {(1, 67)}
        assert getattr(variant.settings, name) < getattr(base.settings, name)
    # Any other choice, or any other model, keeps the profile as it is.
    assert models.get_profile("dreame.hold.w2449n", "generic") is models.GENERIC
    assert models.get_profile("dreame.hold.w2449e") is base
    assert models.get_profile("dreame.hold.w2449g") is base
    assert models.get_profile("dreame.hold.w9999x", "h15_pro_heat") is base


def test_experimental_models(component) -> None:
    """Writable models with controls not confirmed on a real vacuum yet."""
    models = component["models"]
    experimental = {
        model
        for model in ("w2306e", "w2306f", "w2318b", "w2318e", "w2449e", "w2449g", "w2449n",
                      "w2506", "w2506f", "w2515e", "w2625l", "w2619e")
        if (profile := models.get_profile(f"dreame.hold.{model}")).writable and not profile.tested
    }
    assert experimental == {"w2449n", "w2619e"}
