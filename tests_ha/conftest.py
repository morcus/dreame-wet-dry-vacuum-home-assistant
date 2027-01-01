"""Run the integration inside a real Home Assistant, with a fake Dreame cloud.

Run them from the repository's root, in an environment of their own:

    pip install homeassistant pycryptodome "paho-mqtt>=2.0" pytest pytest-asyncio pytest-timeout
    pytest tests_ha

pytest-homeassistant-custom-component is not used: it pins one version of Home
Assistant, often an old one, while these tests must also run on the newest one.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import types
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode

if sys.platform == "win32":
    # Home Assistant does not support Windows: enough to import it there.
    for name in ("fcntl", "resource"):
        sys.modules.setdefault(name, types.ModuleType(name))

from homeassistant import bootstrap, config_entries, loader
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components import dreame_wet_dry_vacuum as integration
from custom_components.dreame_wet_dry_vacuum import (
    api,
    button,
    config_flow,
    coordinator,
    dreame_mqtt,
)
from custom_components.dreame_wet_dry_vacuum.const import DOMAIN

from .fake_cloud import DID, PASSWORD, USERNAME, FakeCloud


class FakeMqtt:
    """The paho client of the last connection; the tests push messages to it."""

    last: FakeMqtt | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.password: str | None = None
        self.topics: list[str] = []
        self.running = False
        FakeMqtt.last = self

    def username_pw_set(self, username: str, password: str) -> None:
        self.password = password

    def tls_set_context(self, context: Any) -> None:
        pass

    def reconnect_delay_set(self, min_delay: int, max_delay: int) -> None:
        pass

    def connect_async(self, host: str, port: int, keepalive: int) -> None:
        pass

    def loop_start(self) -> None:
        self.running = True
        self.on_connect(self, None, None, ReasonCode(PacketTypes.CONNACK, "Success"), None)

    def subscribe(self, topic: str) -> None:
        self.topics.append(topic)

    def disconnect(self) -> None:
        pass

    def loop_stop(self) -> None:
        self.running = False

    def push(self, **props: Any) -> None:
        """Send values as the vacuum does: push(p2_1=5) for 2.1 = 5."""
        params = []
        for name, value in props.items():
            siid, piid = name.removeprefix("p").split("_")
            params.append({"siid": int(siid), "piid": int(piid), "value": value})
        payload = json.dumps({"data": {"method": "properties_changed", "params": params}})
        self.on_message(self, None, types.SimpleNamespace(payload=payload.encode()))


class _NoWait:
    """The asyncio module, without the pauses between two requests."""

    def __getattr__(self, name: str) -> Any:
        return getattr(asyncio, name)

    @staticmethod
    async def sleep(delay: float) -> None:
        await asyncio.sleep(0)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-published",
        action="store_true",
        help="at release time: save the current entities as the published ones",
    )


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], FakeCloud]:
    """Connect the integration to a fake cloud with one vacuum of this model."""

    def _connect(model: str) -> FakeCloud:
        cloud = FakeCloud(model)
        for module in (integration, config_flow):
            monkeypatch.setattr(module, "async_get_clientsession", lambda hass: cloud)
        return cloud

    monkeypatch.setattr(dreame_mqtt.mqtt, "Client", FakeMqtt)
    for module in (api, button, coordinator):
        monkeypatch.setattr(module, "asyncio", _NoWait())
    return _connect


@pytest.fixture
async def hass(tmp_path: Path) -> AsyncIterator[HomeAssistant]:
    """A running Home Assistant with an empty configuration."""
    instance = HomeAssistant(str(tmp_path))
    instance.config.skip_pip = True
    instance.config.country = "FR"
    loader.async_setup(instance)
    instance.config_entries = config_entries.ConfigEntries(instance, {})
    await bootstrap.async_load_base_functionality(instance)
    assert await async_setup_component(instance, "homeassistant", {})
    instance.set_state(CoreState.running)
    yield instance
    await instance.async_stop(force=True)


@pytest.fixture
def problems(caplog: pytest.LogCaptureFixture) -> Callable[[], list[str]]:
    """Return what Home Assistant logged as a warning or worse.

    It includes its notices about code that a later version will refuse.
    """
    caplog.set_level(logging.INFO)

    def _problems() -> list[str]:
        return [
            f"{record.levelname} {record.name}: {record.getMessage()} {record.exc_text or ''}"
            for record in caplog.records
            if record.levelno >= logging.WARNING
            # Shown for every custom integration.
            and "has not been tested by Home Assistant" not in record.getMessage()
        ]

    return _problems


async def settle(hass: HomeAssistant) -> None:
    """Wait for everything in progress, the scans in the background included."""
    await hass.async_block_till_done(wait_background_tasks=True)


async def add_vacuum(hass: HomeAssistant) -> ConfigEntry:
    """Add the vacuum of the fake cloud, as the user does."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": USERNAME, "password": PASSWORD, "region": "eu"}
    )
    await settle(hass)
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    return entry


def entity_id(hass: HomeAssistant, domain: str, key: str) -> str:
    """Return the entity with this unique ID, given without the device ID."""
    found = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{DID}_{key}")
    assert found, f"no {domain} {key}"
    return found


def state(hass: HomeAssistant, domain: str, key: str) -> str:
    """Return the state of an entity."""
    current = hass.states.get(entity_id(hass, domain, key))
    assert current, f"{domain} {key} has no state"
    return current.state


def entities(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return the entities, with the options of each select and enum sensor."""
    found = {}
    for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        name = f"{item.domain} {item.unique_id.removeprefix(f'{DID}_')}"
        if item.disabled_by:
            name += " (disabled)"
        found[name] = (item.capabilities or {}).get("options")
    return dict(sorted(found.items()))
