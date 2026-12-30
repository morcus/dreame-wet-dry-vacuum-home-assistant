"""The coordinator's name is logged by Home Assistant: it must not identify."""
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(
    ("device_info", "expected"),
    [
        ({"model": "dreame.hold.w2306e"}, "dreame_wet_dry_vacuum dreame.hold.w2306e"),
        ({"model": "dreame.hold.w2449e"}, "dreame_wet_dry_vacuum dreame.hold.w2449e"),
        ({}, "dreame_wet_dry_vacuum unknown model"),
    ],
)
def test_coordinator_name_holds_the_model_not_the_device_id(
    component, monkeypatch, device_info, expected
):
    module = component["coordinator"]
    seen = {}

    def init(self, hass, *args, **kwargs):
        seen.update(kwargs)
        self.hass = hass
        self.data = {}

    monkeypatch.setattr(module.DataUpdateCoordinator, "__init__", init)
    coordinator = module.DreameWetDryCoordinator(
        object(), object(), SimpleNamespace(), "secret-did", device_info
    )
    assert seen["name"] == expected
    # The entities' unique IDs still come from the device ID.
    assert coordinator.device_id == "secret-did"
