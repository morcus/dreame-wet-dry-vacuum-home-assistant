"""Import the component's modules without executing the package __init__.py.

custom_components/dreame_wet_dry_vacuum/__init__.py imports homeassistant,
which is neither needed by these unit tests nor installed in CI. Pre-register
stub package objects (with the right __path__) so that submodule imports like
`custom_components.dreame_wet_dry_vacuum.const` resolve directly to the module
files, skipping the package __init__.
"""
import importlib
import sys
import types
from pathlib import Path

import pytest

_COMPONENT_DIR = Path(__file__).parent.parent / "custom_components" / "dreame_wet_dry_vacuum"

_cc = types.ModuleType("custom_components")
_cc.__path__ = [str(_COMPONENT_DIR.parent)]
_pkg = types.ModuleType("custom_components.dreame_wet_dry_vacuum")
_pkg.__path__ = [str(_COMPONENT_DIR)]

sys.modules.setdefault("custom_components", _cc)
sys.modules.setdefault("custom_components.dreame_wet_dry_vacuum", _pkg)


@pytest.fixture
def component(monkeypatch):
    class HAError(Exception):
        def __init__(self, *args, translation_domain=None, translation_key=None):
            super().__init__(*args)
            self.translation_domain = translation_domain
            self.translation_key = translation_key

    class Generic:
        def __class_getitem__(cls, item):
            return cls

    class Entity(Generic):
        def __init__(self, coordinator):
            self.coordinator = coordinator

        @property
        def available(self):
            return self.coordinator.last_update_success

    class Coordinator(Generic):
        def __init__(self, hass, *args, **kwargs):
            self.hass = hass
            self.last_update_success = True
            self.data = {}

        def async_set_updated_data(self, data):
            self.data = data

    class PlatformEntity:
        pass

    class _FakeStore:
        """Settings cache stub: nothing stored, saves are dropped."""

        def __init__(self, *args, **kwargs):
            pass

        async def async_load(self):
            return None

        def async_delay_save(self, *args, **kwargs):
            pass

    adapters = {
        "homeassistant": {},
        "homeassistant.components": {},
        "homeassistant.helpers": {},
        "homeassistant.components.persistent_notification": {
            "async_create": lambda *args, **kw: None
        },
        "homeassistant.components.button": {"ButtonEntity": PlatformEntity},
        "homeassistant.components.binary_sensor": {
            "BinarySensorEntity": PlatformEntity,
            "BinarySensorDeviceClass": types.SimpleNamespace(
                RUNNING="running",
                CONNECTIVITY="connectivity",
                PROBLEM="problem",
                BATTERY_CHARGING="battery_charging",
            ),
        },
        "homeassistant.components.select": {"SelectEntity": PlatformEntity},
        "homeassistant.components.switch": {"SwitchEntity": PlatformEntity},
        "homeassistant.components.time": {"TimeEntity": PlatformEntity},
        "homeassistant.components.update": {"UpdateEntity": PlatformEntity},
        "homeassistant.components.number": {
            "NumberEntity": PlatformEntity,
            "NumberMode": types.SimpleNamespace(SLIDER="slider"),
        },
        "homeassistant.components.sensor": {
            "SensorEntity": PlatformEntity,
            "SensorDeviceClass": types.SimpleNamespace(
                BATTERY="battery", DURATION="duration", ENUM="enum", TIMESTAMP="timestamp"
            ),
            "SensorStateClass": types.SimpleNamespace(
                MEASUREMENT="measurement", TOTAL_INCREASING="total_increasing"
            ),
        },
        "homeassistant.config_entries": {"ConfigEntry": Generic},
        "homeassistant.const": {
            "EntityCategory": types.SimpleNamespace(
                CONFIG="config", DIAGNOSTIC="diagnostic"
            ),
            "CONF_PASSWORD": "password",
            "CONF_USERNAME": "username",
            "EVENT_HOMEASSISTANT_STOP": "homeassistant_stop",
            "Platform": types.SimpleNamespace(
                SENSOR="sensor",
                BINARY_SENSOR="binary_sensor",
                SWITCH="switch",
                NUMBER="number",
                SELECT="select",
                BUTTON="button",
                TIME="time",
                UPDATE="update",
            ),
        },
        "homeassistant.core": {"HomeAssistant": Generic, "callback": lambda f: f},
        "homeassistant.exceptions": {
            "ConfigEntryAuthFailed": HAError,
            "HomeAssistantError": HAError,
            "ConfigEntryNotReady": HAError,
        },
        "homeassistant.helpers.event": {
            "async_track_time_interval": lambda *args: None
        },
        "homeassistant.helpers.storage": {"Store": _FakeStore},
        "homeassistant.helpers.device_registry": {"DeviceInfo": dict},
        "homeassistant.helpers.entity_platform": {"AddEntitiesCallback": Generic},
        "homeassistant.util": {},
        "homeassistant.util.dt": {
            "get_default_time_zone": lambda: __import__("datetime").UTC
        },
        "homeassistant.helpers.update_coordinator": {
            "CoordinatorEntity": Entity,
            "DataUpdateCoordinator": Coordinator,
            "UpdateFailed": HAError,
        },
    }
    for name, attrs in adapters.items():
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    package = "custom_components.dreame_wet_dry_vacuum"
    monkeypatch.setattr(
        sys.modules[package], "DreameWetDryConfigEntry", Generic, raising=False
    )
    imported = [
        "models",
        "coordinator",
        "entity",
        "select",
        "switch",
        "number",
        "sensor",
        "button",
        "binary_sensor",
        "time",
        "update",
    ]
    for name in imported:
        monkeypatch.delitem(sys.modules, f"{package}.{name}", raising=False)
    modules = {name: importlib.import_module(f"{package}.{name}") for name in imported}
    modules["error"] = HAError
    yield modules
    for name in imported:
        sys.modules.pop(f"{package}.{name}", None)


@pytest.fixture
def config_flow_module(component, monkeypatch):
    class Flow:
        def __init_subclass__(cls, **kwargs):
            pass

        def async_show_form(self, **kwargs):
            return kwargs

        def async_create_entry(self, **kwargs):
            return kwargs

    class Country:
        def __call__(self, value):
            return value

    class SelectConfig:
        def __init__(self, *, options, mode=None, translation_key=None, **kwargs):
            self.options = list(options)
            self.mode = mode
            self.translation_key = translation_key

    class Select:
        def __init__(self, config):
            self.config = config

        def __call__(self, value):
            if value not in self.config.options:
                raise ValueError(f"Invalid option: {value}")
            return value

    class TextConfig:
        def __init__(self, *, type=None, **kwargs):
            self.type = type

    class Text:
        def __init__(self, config=None):
            self.config = config

        def __call__(self, value):
            if not isinstance(value, str):
                raise ValueError("Value should be a string")  # noqa: TRY004 -- voluptuous reports ValueError
            return value

    entries = sys.modules["homeassistant.config_entries"]
    monkeypatch.setattr(entries, "ConfigFlow", Flow, raising=False)
    monkeypatch.setattr(entries, "OptionsFlow", Flow, raising=False)
    monkeypatch.setattr(entries, "ConfigFlowResult", dict, raising=False)
    selectors = types.ModuleType("homeassistant.helpers.selector")
    selectors.CountrySelector = Country
    selectors.SelectSelector = Select
    selectors.SelectSelectorConfig = SelectConfig
    selectors.SelectSelectorMode = types.SimpleNamespace(
        DROPDOWN="dropdown", LIST="list"
    )
    selectors.TextSelector = Text
    selectors.TextSelectorConfig = TextConfig
    selectors.TextSelectorType = types.SimpleNamespace(
        PASSWORD="password", TEXT="text"
    )
    monkeypatch.setitem(sys.modules, selectors.__name__, selectors)
    client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    client.async_get_clientsession = lambda hass: None
    monkeypatch.setitem(sys.modules, client.__name__, client)
    name = "custom_components.dreame_wet_dry_vacuum.config_flow"
    monkeypatch.delitem(sys.modules, name, raising=False)
    yield importlib.import_module(name)
    sys.modules.pop(name, None)
