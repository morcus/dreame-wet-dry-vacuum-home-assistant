"""Tests for the diagnostics download: identifiers must never leak."""
import json
import types
from datetime import UTC, datetime

import pytest

from custom_components.dreame_wet_dry_vacuum.diagnostics import (
    REDACTED,
    build_diagnostics,
    redact,
)

SECRETS = (
    "user@example.com",
    "hunter2",
    "1234567890",
    "AA:BB:CC:DD:EE:FF",
    "SN-SECRET-001",
    "My vacuum",
    "Kitchen stick",
    "uid-42",
    "eu.iot.dreame.tech:13267",
    "192.168.1.50",
    "HomeWifi",
    "9876543210123",
    "11:22:33:44:55:66",
    "0A-1B-2C-3D-4E-5F",
)


def _coordinator(model="dreame.hold.w2306e", is_h15=False, mqtt=None, profile=None):
    if profile is None:
        if is_h15:
            profile = types.SimpleNamespace(
                key="h15_pro_heat", name="H15 Pro Heat", tested=True, writable=True
            )
        else:
            profile = types.SimpleNamespace(
                key="h14_pro", name="H14 Pro", tested=True, writable=True
            )
    return types.SimpleNamespace(
        model=model,
        is_h15_pro_heat=is_h15,
        profile=profile,
        api=types.SimpleNamespace(region="eu", iot_prefix="20001"),
        cloud_available=True,
        last_update_success=True,
        mqtt=mqtt,
        props={(2, 1): 13, (3, 1): 100, (1, 55): 1786838400},
        snapshot={
            "battery": 100,
            "status": 13,
            "online": True,
            "model": model,
            "name": "My vacuum",
            "firmware": "4.3.9_0303",
            "mac": "AA:BB:CC:DD:EE:FF",
        },
        device_info_raw={
            "id": "9876543210123",
            "did": "1234567890",
            "model": model,
            # Real H14 Pro records carry the MAC inside a JSON string.
            "property": '{"mac":"11:22:33:44:55:66"}',
            "remark": "seen as 0A-1B-2C-3D-4E-5F",
            "ver": "4.3.9_0303",
            "mac": "AA:BB:CC:DD:EE:FF",
            "sn": "SN-SECRET-001",
            "uid": "uid-42",
            "bindDomain": "eu.iot.dreame.tech:13267",
            "customName": "Kitchen stick",
            "deviceInfo": {"displayName": "My vacuum", "feature": "video"},
            "network": [{"localIp": "192.168.1.50", "SSID": "HomeWifi"}],
        },
        h15_app_defaults={(16, 7), (1, 17)},
        h15_firmware={"version": "4.3.9_0303", "did": "1234567890"},
    )


ENTRY_DATA = {
    "username": "user@example.com",
    "password": "hunter2",
    "region": "eu",
    "country": "DE",
    "device_id": "1234567890",
    "device_model": "dreame.hold.w2306e",
    "device_name": "My vacuum",
}


def test_no_identifier_or_secret_leaks() -> None:
    dump = json.dumps(build_diagnostics(_coordinator(), ENTRY_DATA))
    for secret in SECRETS:
        assert secret not in dump, secret


def test_model_state_and_props_are_kept() -> None:
    diag = build_diagnostics(_coordinator(), ENTRY_DATA)
    assert diag["model"] == "dreame.hold.w2306e"
    assert diag["h15_pro_heat_profile"] is False
    assert diag["profile"] == {
        "key": "h14_pro",
        "name": "H14 Pro",
        "tested": True,
        "writable": True,
        "override": None,
    }
    assert diag["entry"]["data"]["device_model"] == "dreame.hold.w2306e"
    assert diag["entry"]["data"]["region"] == "eu"
    assert diag["entry"]["title"] == REDACTED
    assert diag["props"] == {"1.55": 1786838400, "2.1": 13, "3.1": 100}
    assert diag["snapshot"]["battery"] == 100
    assert diag["snapshot"]["firmware"] == "4.3.9_0303"
    assert diag["device"]["deviceInfo"]["feature"] == "video"
    assert diag["mqtt_connected"] is False
    assert diag["mqtt_history"] == []
    assert diag["mqtt"] is None
    assert diag["iot_prefix"] == "20001"
    assert "h15" not in diag


def test_profile_override_and_generic_in_diagnostics() -> None:
    generic = types.SimpleNamespace(
        key="generic", name="Generic (read-only)", tested=False, writable=False
    )
    coordinator = _coordinator(model="dreame.hold.w9999", profile=generic)
    diag = build_diagnostics(coordinator, ENTRY_DATA, {"profile": "generic"})
    assert diag["profile"] == {
        "key": "generic",
        "name": "Generic (read-only)",
        "tested": False,
        "writable": False,
        "override": "generic",
    }


def test_h15_section_and_mqtt_state() -> None:
    coordinator = _coordinator(
        model="dreame.hold.w2449e",
        is_h15=True,
        mqtt=types.SimpleNamespace(connected=True),
    )
    diag = build_diagnostics(coordinator, ENTRY_DATA)
    assert diag["mqtt_connected"] is True
    assert diag["h15"]["app_default_props"] == ["1.17", "16.7"]
    assert diag["h15"]["firmware"] == {"version": "4.3.9_0303", "did": REDACTED}


def test_redact_is_case_insensitive_and_recursive() -> None:
    data = {"Token": "x", "items": ({"MAC": "y", "ok": 1},), "keep": [1, 2]}
    assert redact(data) == {
        "Token": REDACTED,
        "items": [{"MAC": REDACTED, "ok": 1}],
        "keep": [1, 2],
    }
    # The input is not modified.
    assert data["Token"] == "x"


def test_mac_inside_text_is_removed_but_other_values_stay() -> None:
    diag = build_diagnostics(_coordinator(), ENTRY_DATA)
    device = diag["device"]
    assert device["id"] == REDACTED
    assert device["property"] == REDACTED
    assert device["remark"] == f"seen as {REDACTED}"
    # Firmware versions, model ids and timestamps are not mistaken for MACs.
    assert device["ver"] == "4.3.9_0303"
    assert device["model"] == "dreame.hold.w2306e"
    assert redact("1786901195") == "1786901195"
    assert redact("1.5.6_1047") == "1.5.6_1047"
    assert redact("2024-10-12 13:09:42") == "2024-10-12 13:09:42"


class _FakeMqtt:
    connected = True
    connections = 2
    subscription = ("Granted QoS 0",)
    messages_received = 5
    last_message_at = datetime(2026, 12, 20, 14, 2, 6, 789000, tzinfo=UTC)

    def ignored_messages(self):
        return [
            (
                datetime(2026, 12, 20, 14, 1, 0, tzinfo=UTC),
                {"method": "properties_changed", "data": {"name": "str"}},
            )
        ]

    def recent_changes(self):
        return [
            (
                datetime(2026, 12, 20, 14, 2, 3, 456000, tzinfo=UTC),
                {(16, 7): 3, (1, 8): 6},
            ),
            (
                datetime(2026, 12, 20, 14, 2, 6, tzinfo=UTC),
                {(1, 5): "SN-SECRET-001", (99, 1): "mac AA:BB:CC:DD:EE:FF"},
            ),
        ]


def test_mqtt_history_is_exported_in_order_without_identifiers() -> None:
    diag = build_diagnostics(_coordinator(mqtt=_FakeMqtt()), ENTRY_DATA)
    assert diag["mqtt_history"] == [
        {"at": "2026-12-20T14:02:03.456+00:00", "props": {"1.8": 6, "16.7": 3}},
        {
            "at": "2026-12-20T14:02:06.000+00:00",
            "props": {"1.5": REDACTED, "99.1": f"mac {REDACTED}"},
        },
    ]
    dump = json.dumps(diag)
    for secret in SECRETS:
        assert secret not in dump, secret


def test_mqtt_history_is_empty_without_an_mqtt_client() -> None:
    # MQTT is not started when the cloud gives no broker address.
    diag = build_diagnostics(_coordinator(mqtt=None), ENTRY_DATA)
    assert diag["mqtt_history"] == []


def test_mqtt_stats_tell_what_was_received() -> None:
    diag = build_diagnostics(_coordinator(mqtt=_FakeMqtt()), ENTRY_DATA)
    assert diag["mqtt"] == {
        "broker": "other",
        "account_is_owner": None,
        "connections": 2,
        "subscription": ["Granted QoS 0"],
        "messages_received": 5,
        "last_message_at": "2026-12-20T14:02:06+00:00",
        "ignored_messages": [
            {
                "at": "2026-12-20T14:01:00.000+00:00",
                "shape": {"method": "properties_changed", "data": {"name": REDACTED}},
            }
        ],
    }


def test_mqtt_stats_with_an_older_client_object() -> None:
    # Objects without the counters (e.g. tests, older clients) still export.
    diag = build_diagnostics(
        _coordinator(mqtt=types.SimpleNamespace(connected=True)), ENTRY_DATA
    )
    assert diag["mqtt"] == {
        "broker": "other",
        "account_is_owner": None,
        "connections": None,
        "subscription": [],
        "messages_received": None,
        "last_message_at": None,
        "ignored_messages": [],
    }


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("app.mt.eu.iot.dreame.tech", "app.mt.eu.iot.dreame.tech"),
        ("10000.mt.eu.iot.dreame.tech", "other"),
        ("192.168.1.50", "other"),
        ("app.mt.i2.iot.dreame.tech", "app.mt.i2.iot.dreame.tech"),
        ("app.mt.eu.iot.dreame.tech.home-of-someone.example", "other"),
    ],
)
def test_mqtt_stats_show_only_a_shared_broker(host, expected) -> None:
    diag = build_diagnostics(_coordinator(mqtt=types.SimpleNamespace(host=host)), ENTRY_DATA)
    assert diag["mqtt"]["broker"] == expected


@pytest.mark.parametrize(
    ("account", "owner", "expected"),
    [("uid-42", "uid-42", True), ("uid-42", "uid-7", False), (None, "uid-7", None)],
)
def test_mqtt_stats_tell_whether_the_account_owns_the_vacuum(account, owner, expected) -> None:
    coordinator = _coordinator(mqtt=types.SimpleNamespace())
    coordinator.api.uid = account
    coordinator.device_info_raw["masterUid"] = owner
    diag = build_diagnostics(coordinator, ENTRY_DATA)
    assert diag["mqtt"]["account_is_owner"] is expected
    dump = json.dumps(diag)
    assert "uid-42" not in dump
    assert "uid-7" not in dump
