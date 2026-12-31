"""Quick changes of mind on the T16 self-cleaning and drying switches."""
import asyncio
import json
import types
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from test_t16 import _make_t16_coordinator

COMPONENT = Path(__file__).parents[1] / "custom_components" / "dreame_wet_dry_vacuum"
IDLE, CLEANING = 4, 28
WINDOW = 0.2


@pytest.fixture
def t16(component, monkeypatch):
    """Both switches of a T16 whose activity (1.28) is `device["state"]`.

    `shown` holds the states Home Assistant was given, `checks` the check made
    5 seconds after a command. The optimistic state lasts WINDOW seconds.
    """
    switch = component["switch"].DreameT16TaskSwitch
    monkeypatch.setattr(switch, "_OPTIMISTIC_WINDOW_S", WINDOW)

    def make(state):
        coord = _make_t16_coordinator(component)
        coord.props[(1, 28)] = state
        coord.data = coord._build_data()
        device = {"state": state}
        checks, shown = [], {}

        async def get_properties(_did, keys):
            return [
                {"siid": 1, "piid": 28, "code": 0, "value": device["state"]}
            ] if {"siid": 1, "piid": 28} in keys else []

        def start(coro, _name):
            checks.append(coro)
            return types.SimpleNamespace(done=lambda: True, cancel=lambda: None)

        coord.api.get_properties = get_properties
        coord._start_background = start
        switches = [switch(coord, task, "mdi:water-sync") for task in ("self_clean", "drying")]
        for entity in switches:
            entity.hass = object()
            entity.async_write_ha_state = (
                lambda entity=entity: shown.__setitem__(entity._task, entity.is_on)
            )

        def publish(data):
            coord.data = data
            for entity in switches:
                entity.async_write_ha_state()

        coord.async_set_updated_data = publish

        async def settle():
            """Run the pending checks without their 5 second delay."""
            real_sleep = asyncio.sleep
            with monkeypatch.context() as patch:
                patch.setattr(component["coordinator"].asyncio, "sleep", lambda _s: real_sleep(0))
                while checks:
                    await checks.pop()

        return types.SimpleNamespace(
            coord=coord, switch=switches[0], device=device, shown=shown, settle=settle,
            sent=lambda: [
                call.args[1] for call in coord.api.set_h15_properties.await_args_list
            ],
        )

    return make


@pytest.mark.parametrize("checked", [False, True], ids=["3s", "8s"])
@pytest.mark.parametrize(
    ("state", "first", "command", "error"),
    [
        (IDLE, True, 4, "t16_task_starting"),
        (CLEANING, False, 0, "t16_task_stopping"),
    ],
    ids=["on-off", "off-on"],
)
def test_opposite_request_before_the_vacuum_reacts_is_refused(
    component, t16, state, first, command, error, checked
):
    """Nothing can be sent yet: an error, not a request lost in silence."""
    vacuum = t16(state)

    async def run():
        await vacuum.switch._set_task(first)
        assert vacuum.shown["self_clean"] is first
        if checked:
            await vacuum.settle()
        with pytest.raises(component["error"]) as raised:
            await vacuum.switch._set_task(not first)
        assert raised.value.translation_key == error
        assert raised.value.translation_domain == "dreame_wet_dry_vacuum"
        assert vacuum.shown["self_clean"] is first
        await vacuum.settle()
        # The first command had no effect: the real state is back in the end.
        await asyncio.sleep(WINDOW * 2)

    asyncio.run(run())
    assert vacuum.sent() == [{(1, 1): command}]
    assert vacuum.shown["self_clean"] is not first
    assert vacuum.switch._optimistic is None


def test_late_start_stays_shown_after_a_refused_stop(component, t16):
    vacuum = t16(IDLE)

    async def run():
        await vacuum.switch._set_task(True)
        with pytest.raises(component["error"]):
            await vacuum.switch._set_task(False)
        vacuum.device["state"] = CLEANING
        await vacuum.settle()
        await asyncio.sleep(WINDOW * 2)
        assert vacuum.shown["self_clean"] is True
        # Once it runs, the stop goes through.
        await vacuum.switch._set_task(False)
        vacuum.device["state"] = IDLE
        await vacuum.settle()
        vacuum.switch._cancel_optimistic()

    asyncio.run(run())
    assert vacuum.sent() == [{(1, 1): 4}, {(1, 1): 0}]


@pytest.mark.parametrize(
    ("state", "first", "then", "commands"),
    [(IDLE, True, CLEANING, [4, 0]), (CLEANING, False, IDLE, [0, 4])],
    ids=["on-off", "off-on"],
)
def test_opposite_request_after_the_vacuum_reacted_is_sent(
    t16, state, first, then, commands
):
    vacuum = t16(state)

    async def run():
        await vacuum.switch._set_task(first)
        vacuum.device["state"] = then
        await vacuum.switch._set_task(not first)
        assert vacuum.shown["self_clean"] is not first
        vacuum.device["state"] = state
        await vacuum.settle()
        await asyncio.sleep(WINDOW * 2)

    asyncio.run(run())
    assert vacuum.sent() == [{(1, 1): command} for command in commands]
    assert vacuum.shown["self_clean"] is not first


def test_stop_requested_while_the_start_is_being_sent_is_refused(component, t16):
    vacuum = t16(IDLE)

    async def slow_write(_did, _plan):
        await asyncio.sleep(0.02)
        return True

    vacuum.coord.api.set_h15_properties = AsyncMock(side_effect=slow_write)

    async def run():
        results = await asyncio.gather(
            vacuum.switch._set_task(True),
            vacuum.switch._set_task(False),
            return_exceptions=True,
        )
        assert results[0] is None
        assert isinstance(results[1], component["error"])
        assert results[1].translation_key == "t16_task_starting"
        await vacuum.settle()
        vacuum.switch._cancel_optimistic()

    asyncio.run(run())
    assert vacuum.sent() == [{(1, 1): 4}]


def test_expired_optimistic_state_is_no_reason_to_refuse(t16):
    """The window may end while the request waits, before its timer has run."""
    vacuum = t16(IDLE)

    async def run():
        await vacuum.switch._set_task(True)
        vacuum.switch._optimistic = (True, 0)
        await vacuum.switch._set_task(False)
        await vacuum.settle()

    asyncio.run(run())
    assert vacuum.shown["self_clean"] is False
    assert vacuum.switch._optimistic_timer is None


@pytest.mark.parametrize("key", ["t16_task_starting", "t16_task_stopping"])
def test_messages_exist_in_every_language(key):
    """Hebrew included: its other missing strings are allowed, not these."""
    for path in [COMPONENT / "strings.json", *(COMPONENT / "translations").glob("*.json")]:
        messages = json.loads(path.read_text(encoding="utf-8"))["exceptions"]
        assert messages[key]["message"].strip(), path.name


def test_start_already_done_on_the_vacuum_is_shown(t16):
    """Self-cleaning started with the vacuum's own button, push missed."""
    vacuum = t16(IDLE)
    vacuum.device["state"] = CLEANING
    asyncio.run(vacuum.switch._set_task(True))
    assert vacuum.sent() == []
    assert vacuum.coord.data["1.28"] == CLEANING
    assert vacuum.shown == {"self_clean": True, "drying": False}
