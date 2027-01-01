"""Adding the integration, and signing in again."""
from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState

from custom_components.dreame_wet_dry_vacuum.const import DOMAIN

from .conftest import add_vacuum, settle
from .fake_cloud import DID, PASSWORD, USERNAME, FakeCloud

H14 = "dreame.hold.w2306e"
ACCOUNT = {"username": USERNAME, "password": PASSWORD, "region": "eu"}


async def submit(hass, user_input=ACCOUNT):
    """Open the form that adds the integration and send it."""
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert (form["type"], form["step_id"]) == ("form", "user")
    result = await hass.config_entries.flow.async_configure(form["flow_id"], user_input)
    await settle(hass)
    return result


async def test_other_vacuums_of_the_account_are_ignored(hass, connect):
    cloud = connect(H14)
    cloud.devices.insert(0, FakeCloud.device("999", "dreame.vacuum.r2228o"))
    result = await submit(hass)
    assert result["type"] == "create_entry"
    assert result["data"]["device_id"] == DID
    assert result["result"].state is ConfigEntryState.LOADED


async def test_choice_between_two_vacuums(hass, connect):
    cloud = connect(H14)
    cloud.devices.append(FakeCloud.device("555", "dreame.hold.w2506"))
    form = await submit(hass)
    assert (form["type"], form["step_id"]) == ("form", "device")
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"device_id": "555"}
    )
    assert result["type"] == "create_entry"
    assert result["data"]["device_model"] == "dreame.hold.w2506"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"password_accepted": False}, "invalid_auth"),
        ({"down": True}, "cannot_connect"),
        ({"devices": []}, "no_devices"),
    ],
)
async def test_error_then_second_try(hass, connect, change, error):
    cloud = connect(H14)
    working = {name: getattr(cloud, name) for name in change}
    for name, value in change.items():
        setattr(cloud, name, value)
    form = await submit(hass)
    assert (form["type"], form["errors"]) == ("form", {"base": error})

    for name, value in working.items():
        setattr(cloud, name, value)
    result = await hass.config_entries.flow.async_configure(form["flow_id"], ACCOUNT)
    assert result["type"] == "create_entry"


async def test_same_vacuum_cannot_be_added_twice(hass, connect):
    connect(H14)
    await add_vacuum(hass)
    result = await submit(hass)
    assert (result["type"], result["reason"]) == ("abort", "already_configured")


async def test_password_changed(hass, connect):
    """Home Assistant asks for the new password, then loads the vacuum again."""
    cloud = connect(H14)
    entry = await add_vacuum(hass)
    cloud.password_accepted = False
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"

    form = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"password": "wrong"}
    )
    assert form["errors"] == {"base": "invalid_auth"}
    cloud.password_accepted = True
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"password": "new-password"}
    )
    await settle(hass)
    assert (result["type"], result["reason"]) == ("abort", "reauth_successful")
    assert entry.data["password"] == "new-password"
    assert entry.state is ConfigEntryState.LOADED
