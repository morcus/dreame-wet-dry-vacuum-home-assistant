"""Existing installations: changes of profile and one-time cleanups."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er

from .conftest import add_vacuum, entities, entity_id, settle, state
from .fake_cloud import DID

H14 = "dreame.hold.w2306e"
H15_PRO = "dreame.hold.w2448e"


async def choose_profile(hass, entry, profile):
    """Change the profile in the options of the integration."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(form["flow_id"], {"profile": profile})
    await settle(hass)
    assert entry.state is ConfigEntryState.LOADED


async def restart_as_before(hass, entry, flag):
    """Start again as an installation that did not have this cleanup yet."""
    data = {key: value for key, value in entry.data.items() if key != flag}
    hass.config_entries.async_update_entry(entry, data=data)
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)


async def test_read_only_profile_and_back(hass, connect, problems):
    connect(H15_PRO)
    entry = await add_vacuum(hass)
    before = entities(hass, entry)
    await choose_profile(hass, entry, "generic")
    assert state(hass, "sensor", "3.1") == "97"
    assert "is not supported yet" in problems()[0]
    await choose_profile(hass, entry, "auto")
    assert entities(hass, entry) == before


async def test_h15_pro_was_read_only_until_now(hass, connect):
    """The two sensors of the read-only profile are replaced, once."""
    connect(H15_PRO)
    entry = await add_vacuum(hass)
    registry = er.async_get(hass)
    for key in ("2.1", "3.1"):
        registry.async_get_or_create(
            "sensor", "dreame_wet_dry_vacuum", f"{DID}_{key}", config_entry=entry
        )
    await restart_as_before(hass, entry, "_h15_pro_entity_schema")
    names = entities(hass, entry)
    assert not {"sensor 2.1", "sensor 3.1"} & set(names)
    assert "sensor h15_property_3_1" in names


async def test_cleanup_respects_the_user(hass, connect):
    """A sensor disabled by a cleanup stays enabled once the user wants it."""
    connect(H14)
    entry = await add_vacuum(hass)
    registry = er.async_get(hass)
    sensor = registry.async_get_or_create(
        "sensor", "dreame_wet_dry_vacuum", f"{DID}_1.55", config_entry=entry
    ).entity_id
    registry.async_update_entity(sensor, disabled_by=None)
    await restart_as_before(hass, entry, "_h14_layout_schema")
    assert registry.async_get(sensor).disabled_by is er.RegistryEntryDisabler.INTEGRATION

    registry.async_update_entity(sensor, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert registry.async_get(sensor).disabled_by is None


async def test_entity_renamed_by_the_user(hass, connect):
    connect(H14)
    entry = await add_vacuum(hass)
    registry = er.async_get(hass)
    registry.async_update_entity(
        entity_id(hass, "sensor", "3.1"), new_entity_id="sensor.my_battery"
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert hass.states.get("sensor.my_battery").state == "97"
