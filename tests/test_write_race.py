"""A setting the vacuum changes while a batch is being written (issue #19)."""
import asyncio
from unittest.mock import AsyncMock

import pytest
from test_h15_foamwash_controls import PROPS, _coordinator

MODELS = ("w2515e", "w2449e", "w2449n", "w2625l", "w2619e")


def _device(component, model, pushed):
    coord = _coordinator(component, {**PROPS, (1, 28): 4}, model=f"dreame.hold.{model}")
    coord.props.update({**PROPS, (1, 28): 4})

    async def send(_did, _plan):
        for state in pushed:
            coord._apply_mqtt_state(state)
        return True

    coord.api.set_h15_properties = AsyncMock(side_effect=send)
    return coord


def _close(coord):
    for coro in coord.background.values():
        coro.close()


@pytest.mark.parametrize("model", MODELS)
def test_a_repeated_setting_changed_during_the_write_is_kept(component, model):
    coord = _device(component, model, [{(16, 2): 2}])
    asyncio.run(coord.async_set_h15_setting((16, 1), 3))
    sent = coord.api.set_h15_properties.await_args.args[1]
    assert sent[(16, 2)] == 3  # Repeated as known before the write.
    assert coord.props[(16, 1)] == 3
    assert coord.props[(16, 2)] == 2
    _close(coord)


@pytest.mark.parametrize("model", MODELS)
def test_without_a_push_the_whole_batch_is_applied(component, model):
    coord = _device(component, model, [])
    asyncio.run(coord.async_set_h15_setting((16, 1), 3))
    sent = coord.api.set_h15_properties.await_args.args[1]
    assert {key: coord.props[key] for key in sent} == sent
    _close(coord)


@pytest.mark.parametrize("model", MODELS)
def test_an_old_value_pushed_during_the_write_does_not_undo_the_change(component, model):
    coord = _device(component, model, [{(16, 1): 2, (16, 2): 3}])
    asyncio.run(coord.async_set_h15_setting((16, 1), 3))
    assert (coord.props[(16, 1)], coord.props[(16, 2)]) == (3, 3)
    _close(coord)


@pytest.mark.parametrize("model", MODELS)
def test_a_push_before_the_write_changes_nothing(component, model):
    coord = _device(component, model, [])
    coord._apply_mqtt_state({(16, 2): 2})
    coord.device_values[(16, 2)] = 2
    asyncio.run(coord.async_set_h15_setting((16, 2), 3))
    assert coord.props[(16, 2)] == 3
    _close(coord)


@pytest.mark.parametrize("model", MODELS)
def test_schedule_time_changed_while_a_day_is_written(component, model):
    coord = _device(component, model, [{(1, 76): 600}])
    asyncio.run(coord.async_set_h15_schedule_day(1, True))
    assert coord.props[(1, 76)] == 600
    assert coord.props[(1, 77)] == coord.api.set_h15_properties.await_args.args[1][(1, 77)]
    _close(coord)
