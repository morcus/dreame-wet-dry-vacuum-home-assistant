"""The one-time property scan of the diagnostics download (read-only)."""
import asyncio
import json
import types
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from custom_components.dreame_wet_dry_vacuum import diagnostics
from custom_components.dreame_wet_dry_vacuum.api import (
    DreameAPI,
    DreameAPIError,
    DreameAuthError,
)
from custom_components.dreame_wet_dry_vacuum.const import (
    DIAGNOSTICS_SCAN_KEYS,
    LAST_CLEAN_KEYS,
)
from custom_components.dreame_wet_dry_vacuum.diagnostics import DEVICE_SCAN_KEYS

ALL = [f"{s}.{p}" for s, p in DEVICE_SCAN_KEYS]


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(diagnostics, "_SCAN_RETRY_DELAY", 0)


def _answer(values=None, refused=()):
    """Return a probe that answers every key: refused, or its value (default 0)."""

    async def probe(_device_id, keys):
        return 0, {
            key: (-4004, None) if key in refused else (0, (values or {}).get(key, 0))
            for key in keys
        }

    return AsyncMock(side_effect=probe)


APP_SETTINGS = {"app_code": "1240", "version": 9, "settings": {"isSupportHotWaterMode": True}}


def _coordinator(probe=None, cache=None, online=True, dates=None):
    return types.SimpleNamespace(
        device_id="did-secret",
        model="dreame.hold.unknown",
        snapshot={"online": online},
        device_info_raw={"model": "dreame.hold.unknown"},
        props={(2, 1): 4},
        diagnostics_scans={},
        diagnostics_answers={},
        diagnostics_task=None,
        app_settings=None,
        app_settings_task=None,
        _start_background=lambda coro, name: asyncio.create_task(coro),
        mqtt=None,
        api=types.SimpleNamespace(
            get_status_rows=AsyncMock(
                return_value={
                    key: (value, (dates or {}).get(key)) for key, value in (cache or {}).items()
                }
            ),
            probe_properties=probe or _answer(),
            set_property=AsyncMock(),
            get_app_settings=AsyncMock(return_value=APP_SETTINGS),
        ),
    )


def _scan(coordinator):
    return asyncio.run(diagnostics.async_scan(coordinator))


def test_scan_never_asks_for_the_serial_number():
    assert (1, 5) not in DIAGNOSTICS_SCAN_KEYS
    assert len(set(DIAGNOSTICS_SCAN_KEYS)) == len(DIAGNOSTICS_SCAN_KEYS)


def test_scan_reports_cache_and_device_side_by_side():
    coord = _coordinator(
        _answer({(1, 84): 0, (16, 7): 4}, refused={(23, 1), (24, 1)}),
        {"1.84": 1, "2.1": 4, "1.5": "SERIAL", "9.9": 3, "3.1": None},
    )
    scan = _scan(coord)
    assert scan["cache"]["status"] == scan["device"]["status"] == "complete"
    assert scan["cache"]["props"] == {"1.84": 1, "2.1": 4}
    assert scan["device"]["props"]["1.84"] == 0
    assert scan["device"]["props"]["16.7"] == 4
    assert scan["device"]["refused"] == {"-4004": ["23.1", "24.1"]}
    assert scan["device"]["no_answer"] == []
    assert "23.1" not in scan["device"]["props"]
    json.dumps(scan)


@pytest.mark.parametrize(
    ("sent", "shown"),
    [
        (1782000000000, {"1.14": "2026-06-21T00:00:00+00:00"}),
        ("1782000000000", {"1.14": "2026-06-21T00:00:00+00:00"}),
        (None, {}),
        ("", {}),
        ("somewhere", {"1.14": "unknown format"}),
        ({"did": "did-secret"}, {"1.14": "unknown format"}),
        (10**30, {"1.14": "unknown format"}),
    ],
)
def test_scan_shows_when_the_cloud_saved_a_value(sent, shown):
    scan = _scan(_coordinator(cache={"1.14": 30, "9.9": 3}, dates={"1.14": sent, "9.9": 1}))
    assert scan["cache"]["props"] == {"1.14": 30}
    assert scan["cache"]["updated"] == shown
    assert "did-secret" not in json.dumps(scan)


def test_scan_only_reads_and_leaves_the_entities_alone():
    coord = _coordinator(_answer({(2, 1): 99}), {"2.1": 98})
    _scan(coord)
    assert coord.props == {(2, 1): 4}
    coord.api.set_property.assert_not_awaited()


def test_the_last_clean_is_never_asked_to_the_vacuum():
    # Issue #19: outside a cleaning it answers its own clock, kept by the cloud.
    coord = _coordinator(cache={"1.47": 1798460737, "1.64": 391})
    scan = _scan(coord)
    asked = {key for call in coord.api.probe_properties.await_args_list for key in call.args[1]}
    assert asked == set(DIAGNOSTICS_SCAN_KEYS) - LAST_CLEAN_KEYS
    assert scan["cache"]["props"] == {"1.47": 1798460737, "1.64": 391}
    assert scan["device"]["status"] == "complete"
    assert scan["device"]["no_answer"] == []


def test_requests_are_small_and_each_property_is_asked_once():
    coord = _coordinator()
    _scan(coord)
    chunks = [call.args[1] for call in coord.api.probe_properties.await_args_list]
    assert max(map(len, chunks)) <= 10
    assert [key for chunk in chunks for key in chunk] == list(DEVICE_SCAN_KEYS)


def test_only_unanswered_properties_are_asked_again():
    first = DIAGNOSTICS_SCAN_KEYS[:10]
    answered = _answer()
    calls = []

    async def probe(device_id, keys):
        calls.append(tuple(keys))
        if len(calls) == 1:
            return 80001, {}
        return await answered(device_id, keys)

    scan = _scan(_coordinator(AsyncMock(side_effect=probe)))
    assert calls[-1] == calls[0] == first
    assert scan["device"]["status"] == "complete"
    assert scan["device"]["request_codes"] == {"80001": 1, "0": len(calls) - 1}


def test_a_silent_vacuum_is_reported_and_retries_are_bounded():
    coord = _coordinator(AsyncMock(return_value=(80001, {})))
    device = _scan(coord)["device"]
    batches = -(-len(DEVICE_SCAN_KEYS) // 10)
    assert device["status"] == "partial"
    assert device["request_codes"] == {"80001": 3 * batches}
    assert device["props"] == device["refused"] == {}
    assert sorted(device["no_answer"]) == sorted(ALL)


def test_an_offline_vacuum_is_not_asked():
    coord = _coordinator(online=False, cache={"2.1": 2})
    scan = _scan(coord)
    assert scan["device"]["status"] == "skipped: offline"
    assert scan["cache"]["props"] == {"2.1": 2}
    coord.api.probe_properties.assert_not_awaited()


def test_time_limit_keeps_what_was_read(monkeypatch):
    monkeypatch.setattr(diagnostics, "SCAN_DEVICE_TIMEOUT", 0.05)
    answered = _answer()

    async def probe(device_id, keys):
        if (2, 1) not in keys:
            await asyncio.sleep(30)
        return await answered(device_id, keys)

    device = _scan(_coordinator(AsyncMock(side_effect=probe)))["device"]
    assert device["status"] == "time limit reached"
    assert len(device["props"]) == 10
    assert len(device["no_answer"]) == len(DEVICE_SCAN_KEYS) - 10


def test_android_gets_its_download_and_the_scan_goes_on(monkeypatch):
    # Android gives up on a download that sends nothing for 20 seconds.
    assert diagnostics.SCAN_CACHE_TIMEOUT + diagnostics.SCAN_DEVICE_WAIT <= 17
    monkeypatch.setattr(diagnostics, "SCAN_DEVICE_WAIT", 0.02)
    answered = _answer({(26, 2): 1})
    slow = asyncio.Event()

    async def probe(device_id, keys):
        if (2, 1) not in keys:
            await slow.wait()
        return await answered(device_id, keys)

    async def two_downloads():
        coord = _coordinator(AsyncMock(side_effect=probe))
        first = (await diagnostics.async_scan(coord))["device"]
        slow.set()
        await coord.diagnostics_task
        slow.clear()
        return first, (await diagnostics.async_scan(coord))["device"]

    first, second = asyncio.run(two_downloads())
    assert first["status"] == second["status"] == "still running"
    assert len(first["props"]) == 10
    assert len(first["no_answer"]) == len(DEVICE_SCAN_KEYS) - 10
    # Read after the first download, while nobody was waiting.
    assert second["no_answer"] == []
    assert second["earlier_props"]["26.2"] == 1


def test_a_change_is_seen_for_a_value_read_after_the_first_download(monkeypatch):
    monkeypatch.setattr(diagnostics, "SCAN_DEVICE_WAIT", 0.02)

    async def two_downloads():
        go = asyncio.Event()
        before = _answer({(26, 2): 1})

        async def probe(device_id, keys):
            await go.wait()
            return await before(device_id, keys)

        coord = _coordinator(AsyncMock(side_effect=probe), {"2.1": 4})
        first = await diagnostics.async_scan(coord)
        go.set()
        await coord.diagnostics_task
        coord.api.probe_properties = _answer({(26, 2): 0})
        return first, await diagnostics.async_scan(coord)

    first, second = asyncio.run(two_downloads())
    assert first["device"]["props"] == {}
    assert second["device"]["changed_since_last_download"] == {
        "since": first["at"], "props": {"26.2": {"from": 1, "to": 0}},
    }


def test_a_new_download_replaces_the_scan_still_running(monkeypatch):
    monkeypatch.setattr(diagnostics, "SCAN_DEVICE_WAIT", 0.02)

    async def silent(_device_id, _keys):
        await asyncio.sleep(30)

    async def two_downloads():
        coord = _coordinator(AsyncMock(side_effect=silent))
        await diagnostics.async_scan(coord)
        first = coord.diagnostics_task
        coord.api.probe_properties = _answer()
        return first, await diagnostics.async_scan(coord)

    first, scan = asyncio.run(two_downloads())
    assert first.cancelled()
    assert scan["device"]["status"] == "complete"


def test_failed_reads_never_prevent_the_download_or_show_their_message():
    coord = _coordinator(AsyncMock(side_effect=DreameAPIError("did-secret")))
    coord.api.get_status_rows.side_effect = DreameAPIError("did-secret")
    scan = _scan(coord)
    assert scan["cache"]["status"] == "DreameAPIError"
    assert scan["device"]["status"] == "partial"
    assert set(scan["device"]["request_codes"]) == {"DreameAPIError"}
    assert "did-secret" not in json.dumps(scan)


def test_refused_login_stops_the_scan():
    coord = _coordinator(AsyncMock(side_effect=DreameAuthError("no")))
    assert _scan(coord)["device"]["status"] == "DreameAuthError"
    assert coord.api.probe_properties.await_count == 1


def test_second_download_shows_the_setting_that_changed():
    coord = _coordinator(_answer({(16, 7): 1}), {"16.7": 1, "3.1": 80})
    first = _scan(coord)
    assert first["device"]["changed_since_last_download"] is None
    coord.api.probe_properties = _answer({(16, 7): 4})
    second = _scan(coord)
    assert second["device"]["changed_since_last_download"] == {
        "since": first["at"], "props": {"16.7": {"from": 1, "to": 4}},
    }
    # The cache did not follow: the two sources are compared separately.
    assert second["cache"]["changed_since_last_download"]["props"] == {}


def test_a_failed_download_keeps_the_values_to_compare_with():
    coord = _coordinator(_answer({(1, 9): 0}))
    first = _scan(coord)
    coord.api.probe_properties = AsyncMock(return_value=(80001, {}))
    assert _scan(coord)["device"]["changed_since_last_download"] is None
    coord.api.probe_properties = _answer({(1, 9): 1})
    changed = _scan(coord)["device"]["changed_since_last_download"]
    assert changed == {"since": first["at"], "props": {"1.9": {"from": 0, "to": 1}}}


def test_answers_add_up_over_several_downloads():
    answered = _answer({(16, 7): 4}, refused={(16, 8)})
    asked = []

    async def probe(device_id, keys):
        """Answer a single request per download, like a vacuum at rest."""
        asked.append(tuple(keys))
        return await answered(device_id, keys) if len(asked) == 1 else (80001, {})

    coord = _coordinator(AsyncMock(side_effect=probe))
    first = _scan(coord)["device"]
    assert first["props"]["16.7"] == 4 and first["earlier_props"] == {}
    assert len(first["no_answer"]) == len(ALL) - 10

    asked.clear()
    second = _scan(coord)["device"]
    # What is still missing is asked first; known answers are asked again last.
    assert asked[0] == DIAGNOSTICS_SCAN_KEYS[10:20]
    assert "16.7" not in second["props"]
    assert second["earlier_props"]["16.7"] == 4
    assert second["refused"] == {"-4004": ["16.8"]}
    assert len(second["no_answer"]) == len(ALL) - 20
    assert not set(second["props"]) & set(second["earlier_props"])


def test_property_changes_are_exported_with_the_serial_number_hidden():
    at = datetime(2026, 12, 29, 13, 57, 53, tzinfo=UTC)
    mqtt = types.SimpleNamespace(
        property_changes=lambda: {(1, 84): [(at, 1), (at, 0)], (1, 5): [(at, "SERIAL")]}
    )
    changes = diagnostics._prop_changes(mqtt)
    assert [item["value"] for item in changes["1.84"]] == [1, 0]
    assert changes["1.84"][0]["at"] == "2026-12-29T13:57:53.000+00:00"
    assert changes["1.5"][0]["value"] == diagnostics.REDACTED
    assert diagnostics._prop_changes(None) == {}


def test_downloaded_file_contains_the_scan_for_an_unknown_model():
    coord = _coordinator()
    entry = types.SimpleNamespace(runtime_data=coord, data={"password": "hunter2"}, options={})
    result = asyncio.run(diagnostics.async_get_config_entry_diagnostics(None, entry))
    assert result["scan"]["device"]["status"] == "complete"
    assert result["prop_changes"] == {}
    text = json.dumps(result)
    assert "hunter2" not in text and "did-secret" not in text


def _download(coord, times=1):
    """Return the files of several downloads in a row."""
    entry = types.SimpleNamespace(runtime_data=coord, data={}, options={})

    async def run():
        return [
            await diagnostics.async_get_config_entry_diagnostics(None, entry)
            for _ in range(times)
        ]

    return asyncio.run(run())


@pytest.mark.parametrize("online", [True, False])
def test_app_settings_are_read_once(online):
    coord = _coordinator(online=online)
    for result in _download(coord, times=2):
        assert result["app"] == {"status": "complete", **APP_SETTINGS}
    coord.api.get_app_settings.assert_awaited_once_with("dreame.hold.unknown")


@pytest.mark.parametrize(("answer", "status"), [
    (None, "nothing for this model on this server"),
    (DreameAPIError("Request failed (500)"), "Request failed (500)"),
    (RuntimeError("did-secret"), "RuntimeError"),
])
def test_app_settings_that_fail_do_not_spoil_the_file(answer, status):
    coord = _coordinator()
    coord.api.get_app_settings = AsyncMock(side_effect=[answer, APP_SETTINGS])
    first, second = _download(coord, times=2)
    assert first["app"] == {"status": status}
    assert first["scan"]["device"]["status"] == "complete"
    # Asked again by the next download.
    assert second["app"]["status"] == "complete"


def test_slow_app_settings_do_not_hold_the_download(monkeypatch):
    monkeypatch.setattr(diagnostics, "SCAN_CACHE_TIMEOUT", 0.05)
    monkeypatch.setattr(diagnostics, "SCAN_DEVICE_WAIT", 0.05)
    coord = _coordinator()
    ready = asyncio.Event()

    async def slow(_model):
        await ready.wait()
        return APP_SETTINGS

    coord.api.get_app_settings = AsyncMock(side_effect=slow)
    entry = types.SimpleNamespace(runtime_data=coord, data={}, options={})

    async def run():
        first = await diagnostics.async_get_config_entry_diagnostics(None, entry)
        ready.set()
        second = await diagnostics.async_get_config_entry_diagnostics(None, entry)
        return first["app"], second["app"]

    first, second = asyncio.run(run())
    assert first == {"status": "still running"}
    assert second["status"] == "complete"
    coord.api.get_app_settings.assert_awaited_once()


def test_probe_keeps_refused_rows_and_drops_unrequested_ones():
    api = DreameAPI.__new__(DreameAPI)
    api._get_properties_result = AsyncMock(return_value={"code": "0", "data": {"result": [
        {"siid": 1, "piid": 84, "code": 0, "value": "1"},
        {"siid": "23", "piid": "1", "code": "-4004"},
        {"siid": 1, "piid": 5, "code": 0, "value": "SERIAL"},
        {"siid": 16, "piid": 7, "code": "text"},
        "noise",
    ]}})
    code, rows = asyncio.run(api.probe_properties("did", [(1, 84), (23, 1), (16, 7)]))
    assert code == 0
    assert rows == {(1, 84): (0, 1), (23, 1): (-4004, None), (16, 7): ("invalid", None)}


def test_probe_without_an_answer():
    api = DreameAPI.__new__(DreameAPI)
    api._get_properties_result = AsyncMock(return_value={"code": 80001, "data": None})
    assert asyncio.run(api.probe_properties("did", [(2, 1)])) == (80001, {})
