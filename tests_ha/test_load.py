"""Every model loads in Home Assistant and keeps the entities already published."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntryState

from custom_components.dreame_wet_dry_vacuum.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.dreame_wet_dry_vacuum.models import (
    MODEL_PROFILES,
    MODEL_VARIANTS,
    get_profile,
)

from .conftest import FakeMqtt, add_vacuum, entities, settle
from .fake_cloud import DID, PASSWORD, SERIAL, UID, USERNAME, VACUUMS

# Entities of the last release, by model: their unique IDs and the options of
# the selects and enum sensors, all used in the users' automations.
PUBLISHED = Path(__file__).parent / "published_entities.json"


def test_every_profile_has_a_vacuum():
    tested = {get_profile(model).key for model in VACUUMS}
    assert {profile.key for profile in MODEL_PROFILES.values()} <= tested
    assert {model for _, model in MODEL_VARIANTS} <= set(VACUUMS)


@pytest.mark.parametrize("model", VACUUMS)
async def test_model_loads_and_unloads(hass, connect, problems, model):
    connect(model)
    entry = await add_vacuum(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.async_all()
    assert FakeMqtt.last.running

    diagnostics = json.dumps(
        await async_get_config_entry_diagnostics(hass, entry), default=str
    )
    for secret in (USERNAME, PASSWORD, UID, DID.strip("-"), SERIAL, "secret-token"):
        assert secret not in diagnostics
    # The cloud's date of each cached value is there, in a readable form.
    assert '"2.1": "2026-06-21T00:00:00+00:00"' in diagnostics

    assert await hass.config_entries.async_unload(entry.entry_id)
    await settle(hass)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not FakeMqtt.last.running

    found = problems()
    if not get_profile(model).writable:
        assert "is not supported yet" in found.pop(0)
    assert found == []


@pytest.mark.parametrize("model", VACUUMS)
async def test_published_entities_are_kept(hass, connect, request, model):
    connect(model)
    current = entities(hass, await add_vacuum(hass))
    published = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    if request.config.getoption("--update-published"):
        published[model] = current
        text = json.dumps(published, indent=1, sort_keys=True)
        PUBLISHED.write_text(text + "\n", encoding="utf-8", newline="\n")
    for name, options in published.get(model, {}).items():
        assert name in current, f"{name} was removed, renamed, or enabled / disabled"
        missing = set(options or ()) - set(current[name] or ())
        assert not missing, f"{name} lost the options {missing}"


@pytest.mark.parametrize("model", VACUUMS)
async def test_restart_keeps_the_same_entities(hass, connect, model):
    connect(model)
    entry = await add_vacuum(hass)
    before = entities(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert entities(hass, entry) == before
