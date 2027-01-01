"""Diagnostics download for Dreame wet & dry vacuums.

Adapted from the diagnostics module of the rickylabs fork
(https://github.com/rickylabs/dreame-wet-dry-vacuum-home-assistant).

The file is meant to be attached to a public issue, for instance when a model
is not supported yet, so account and device identifiers are removed. The model
id, the state values and the property numbers stay: they are what is needed to
add or fix a model.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .api import DreameAPIError, DreameAuthError
from .const import CONF_PROFILE, DIAGNOSTICS_SCAN_KEYS, LAST_CLEAN_KEYS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from . import DreameWetDryConfigEntry

REDACTED = "**REDACTED**"

# Seconds the download may wait for the cloud cache, then for the vacuum. Android
# gives up on a download that sends nothing for 20 seconds, so stay below that.
SCAN_CACHE_TIMEOUT = 5
SCAN_DEVICE_WAIT = 12
# The scan of the vacuum then goes on alone, for the next download.
SCAN_DEVICE_TIMEOUT = 90
# Properties asked to the vacuum itself; the others come from the cache only.
DEVICE_SCAN_KEYS = tuple(key for key in DIAGNOSTICS_SCAN_KEYS if key not in LAST_CLEAN_KEYS)
# Larger requests time out on the device (see DreameAPI.read_properties).
_SCAN_CHUNK = 10
_SCAN_ATTEMPTS = 3
_SCAN_RETRY_DELAY = 2

# Matched case-insensitively, at any depth (nested dicts and lists).
TO_REDACT = frozenset(
    key.lower()
    for key in (
        # account
        "username",
        "email",
        "password",
        "access_token",
        "refresh_token",
        "token",
        "uid",
        "masterUid",
        "masterName",
        "ownerId",
        "nickName",
        "phone",
        # device identity and location
        "did",
        # cloud record id of the device ("productId" and the like are kept)
        "id",
        # free-form JSON text from the device record; it holds the MAC
        "property",
        "device_id",
        "deviceId",
        "device_name",
        "mac",
        "sn",
        "serial",
        "serialNumber",
        "bindDomain",
        "bind_domain",
        "customName",
        "displayName",
        "name",
        "ip",
        "localip",
        "ssid",
        "bssid",
        "lat",
        "lon",
        "latitude",
        "longitude",
        "city",
        "address",
    )
)


# A MAC address anywhere inside a text value, e.g. in a JSON string.
_MAC_RE = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")


def redact(data: Any) -> Any:
    """Return a copy of data with every sensitive key's value replaced.

    Keys are matched by name; MAC addresses are also removed from inside any
    text value, since some fields embed device details as JSON strings.
    """
    if isinstance(data, str):
        return _MAC_RE.sub(REDACTED, data)
    if isinstance(data, Mapping):
        return {
            key: REDACTED if str(key).lower() in TO_REDACT else redact(value)
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [redact(item) for item in data]
    return data


# Property 1.5 holds the device serial number.
_SERIAL_PROP = (1, 5)


def _prop_value(pair: tuple[int, int], value: Any) -> Any:
    return REDACTED if pair == _SERIAL_PROP else redact(value)


def _props(props: Mapping[tuple[int, int], Any]) -> dict[str, Any]:
    """Return properties as {"siid.piid": value}, without identifiers."""
    return {
        f"{pair[0]}.{pair[1]}": _prop_value(pair, value)
        for pair, value in sorted(props.items())
    }


def _mqtt_history(mqtt: Any) -> list[dict[str, Any]]:
    """Return the MQTT client's recent property changes, oldest first."""
    recent_changes = getattr(mqtt, "recent_changes", None)
    if not callable(recent_changes):
        return []
    return [
        {"at": at.isoformat(timespec="milliseconds"), "props": _props(changes)}
        for at, changes in recent_changes()
    ]


def _prop_changes(mqtt: Any) -> dict[str, list[dict[str, Any]]]:
    """Return the latest distinct values of each property, oldest first."""
    property_changes = getattr(mqtt, "property_changes", None)
    if not callable(property_changes):
        return {}
    return {
        f"{pair[0]}.{pair[1]}": [
            {
                "at": at.isoformat(timespec="milliseconds"),
                "value": _prop_value(pair, value),
            }
            for at, value in values
        ]
        for pair, values in sorted(property_changes().items())
    }


def _write_history(coordinator: Any) -> list[dict[str, Any]]:
    """Return the latest H15 / T16 writes, oldest first, with the answers."""
    writes = []
    for record in list(getattr(coordinator, "write_history", None) or ()):
        item = {
            "at": record["at"].isoformat(timespec="milliseconds"),
            "props": _props(record["props"]),
            "confirmed": record["confirmed"],
            "answer": redact(record["answer"]),
        }
        # What the vacuum itself answered a few seconds later.
        for key in ("read_back", "read_back_codes"):
            if key in record:
                item[key] = _props(record[key])
        if "read_back_error" in record:
            item["read_back_error"] = record["read_back_error"]
        writes.append(item)
    return writes


# The broker shared by the accounts of a region. Any other host is not shown.
_APP_BROKER_RE = re.compile(r"^app\.mt\.[a-z0-9]{2,3}\.iot\.[a-z]+\.[a-z]+$")


def _mqtt_stats(mqtt: Any, coordinator: Any) -> dict[str, Any] | None:
    """Return what the MQTT client received, to tell why a history is empty."""
    if mqtt is None:
        return None
    last = getattr(mqtt, "last_message_at", None)
    ignored = getattr(mqtt, "ignored_messages", None)
    host = str(getattr(mqtt, "host", None) or "")
    account = getattr(coordinator.api, "uid", None)
    owner = coordinator.device_info_raw.get("masterUid")
    return {
        "broker": host if _APP_BROKER_RE.match(host) else "other",
        # The account is part of the topic: a shared vacuum may stay silent.
        "account_is_owner": str(account) == str(owner) if account and owner else None,
        "connections": getattr(mqtt, "connections", None),
        # The broker's answer to the subscription, e.g. "Granted QoS 0".
        "subscription": list(getattr(mqtt, "subscription", None) or []),
        "messages_received": getattr(mqtt, "messages_received", None),
        "last_message_at": last.isoformat(timespec="seconds") if last else None,
        # Structure only (no values) of recent messages without a change.
        "ignored_messages": [
            {"at": at.isoformat(timespec="milliseconds"), "shape": redact(shape)}
            for at, shape in (ignored() if callable(ignored) else [])
        ],
    }


def build_diagnostics(
    coordinator: Any,
    entry_data: Mapping[str, Any],
    entry_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Collect what is useful to support a model, without identifiers."""
    mqtt = getattr(coordinator, "mqtt", None)
    is_h15 = bool(getattr(coordinator, "is_h15_pro_heat", False))
    profile = getattr(coordinator, "profile", None)
    is_t16 = bool(getattr(profile, "is_t16", False))
    override = (entry_options or {}).get(CONF_PROFILE)
    result: dict[str, Any] = {
        "entry": {"title": REDACTED, "data": redact(dict(entry_data))},
        "model": coordinator.model,
        "h15_pro_heat_profile": is_h15,
        "profile": {
            "key": getattr(profile, "key", None),
            "name": getattr(profile, "name", None),
            "tested": getattr(profile, "tested", None),
            "writable": getattr(profile, "writable", None),
            "override": override,
        },
        "region": getattr(coordinator.api, "region", None),
        "iot_prefix": getattr(coordinator.api, "iot_prefix", None),
        "cloud_available": getattr(coordinator, "cloud_available", None),
        "last_update_success": getattr(coordinator, "last_update_success", None),
        "mqtt_connected": bool(mqtt and getattr(mqtt, "connected", False)),
        "props": _props(coordinator.props),
        # Recent MQTT messages, oldest first: shows which properties changed,
        # and in which order, while settings were changed in the app.
        "mqtt_history": _mqtt_history(mqtt),
        # The same changes by property: a long cycle fills the list above, but
        # cannot push out the settings changed before it.
        "prop_changes": _prop_changes(mqtt),
        "mqtt": _mqtt_stats(mqtt, coordinator),
        "write_history": _write_history(coordinator),
        "snapshot": redact(dict(coordinator.snapshot)),
        "device": redact(dict(coordinator.device_info_raw)),
    }
    if is_h15 or getattr(profile, "key", None) == "h15_pro":
        result["h15"] = {
            "app_default_props": sorted(
                f"{siid}.{piid}" for siid, piid in coordinator.h15_app_defaults
            ),
            "firmware": redact(dict(coordinator.h15_firmware or {})),
        }
    if is_t16:
        result["t16"] = {
            "app_default_props": sorted(
                f"{siid}.{piid}"
                for siid, piid in getattr(coordinator, "h15_app_defaults", ())
            ),
            "firmware": redact(
                dict(getattr(coordinator, "h15_firmware", None) or {})
            ),
        }
    return result


def _cache_date(value: Any) -> str | None:
    """Return the date the cloud gives for a cached value, in UTC.

    Other Dreame devices get it in milliseconds; anything else is only reported
    as such.
    """
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, UTC).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unknown format"


async def _scan_cache(
    coordinator: Any,
) -> tuple[str, dict[tuple[int, int], Any], dict[tuple[int, int], str]]:
    """Read the known properties from the cloud cache, and their dates."""
    keys = {f"{siid}.{piid}": (siid, piid) for siid, piid in DIAGNOSTICS_SCAN_KEYS}
    try:
        async with asyncio.timeout(SCAN_CACHE_TIMEOUT):
            rows = await coordinator.api.get_status_rows(coordinator.device_id, list(keys))
    except Exception as err:  # noqa: BLE001 - the file is still useful without it
        return type(err).__name__, {}, {}
    known = {
        keys[key]: row for key, row in rows.items() if key in keys and row[0] is not None
    }
    values = {pair: value for pair, (value, _updated) in known.items()}
    dates = {pair: _cache_date(updated) for pair, (_value, updated) in known.items()}
    return "complete", values, {pair: date for pair, date in dates.items() if date}


@dataclass
class _DeviceScan:
    """Progress of one scan of the vacuum; it can outlive the download."""

    rows: dict[tuple[int, int], tuple[Any, Any]] = field(default_factory=dict)
    requests: Counter = field(default_factory=Counter)
    status: str = "still running"


async def _scan_device(coordinator: Any, scan: _DeviceScan) -> None:
    """Ask the vacuum itself for the known properties (read-only).

    Fills {(siid, piid): (code, value)} for the properties it answered, how many
    requests got each cloud code, and the outcome. A vacuum may answer only now
    and then, whatever its state (seen on an H14 Pro), so the properties no
    earlier download got come first.
    """
    answers = coordinator.diagnostics_answers
    known = set(answers)
    keys = sorted(DEVICE_SCAN_KEYS, key=lambda key: key in known)
    if coordinator.snapshot.get("online") is False:
        scan.status = "skipped: offline"
        return
    try:
        async with asyncio.timeout(SCAN_DEVICE_TIMEOUT):
            for attempt in range(_SCAN_ATTEMPTS):
                missing = [key for key in keys if key not in scan.rows]
                if not missing:
                    break
                if attempt:
                    await asyncio.sleep(_SCAN_RETRY_DELAY)
                for start in range(0, len(missing), _SCAN_CHUNK):
                    chunk = missing[start : start + _SCAN_CHUNK]
                    try:
                        code, answered = await coordinator.api.probe_properties(
                            coordinator.device_id, chunk
                        )
                    except DreameAuthError:
                        raise
                    except DreameAPIError as err:
                        scan.requests[type(err).__name__] += 1
                        continue
                    scan.requests[str(code)] += 1
                    scan.rows.update(answered)
                    answers.update(answered)
    except TimeoutError:
        # Each unanswered request takes 8 to 9 seconds.
        scan.status = "time limit reached"
    except Exception as err:  # noqa: BLE001 - keep what was read so far
        scan.status = type(err).__name__
    else:
        complete = all(key in scan.rows for key in DEVICE_SCAN_KEYS)
        scan.status = "complete" if complete else "partial"


async def _start_device_scan(coordinator: Any) -> _DeviceScan:
    """Start a scan and wait for it a little; it goes on after the download."""
    previous = coordinator.diagnostics_task
    if previous is not None and not previous.done():
        # Its answers are kept. Start again to see what changed since then.
        previous.cancel()
        await asyncio.wait({previous})
    # Also compare with what the previous scan read after its download.
    scans = coordinator.diagnostics_scans
    if last := scans.get("device") or scans.get("cache"):
        read = {
            key: value
            for key, (code, value) in coordinator.diagnostics_answers.items()
            if code == 0
        }
        if read:
            scans["device"] = (last[0], read)
    scan = _DeviceScan()
    task = coordinator._start_background(
        _scan_device(coordinator, scan), "dreame_diagnostics_scan"
    )
    coordinator.diagnostics_task = task
    await asyncio.wait({task}, timeout=SCAN_DEVICE_WAIT)
    return scan


def _changes_since_last_scan(
    coordinator: Any, source: str, at: datetime, values: dict[tuple[int, int], Any]
) -> dict[str, Any] | None:
    """Compare with the previous download, then remember this one.

    Only properties read both times are compared. When nothing could be read,
    the earlier values are kept for the next download.
    """
    previous = coordinator.diagnostics_scans.get(source)
    if not values:
        return None
    if previous is None:
        coordinator.diagnostics_scans[source] = (at, values)
        return None
    since, old = previous
    # A property the vacuum did not answer this time keeps its last value.
    coordinator.diagnostics_scans[source] = (at, {**old, **values})
    changed = [key for key in values if key in old and old[key] != values[key]]
    before = _props({key: old[key] for key in changed})
    after = _props({key: values[key] for key in changed})
    return {
        "since": since.isoformat(timespec="seconds"),
        "props": {key: {"from": before[key], "to": after[key]} for key in after},
    }


async def async_scan(coordinator: Any) -> dict[str, Any]:
    """Read every property the app knows, once, without changing any entity.

    An unknown model reports most of its settings only when asked, so its
    `props` alone do not tell which ones it has. Never raises for a failed read.
    """
    at = datetime.now(UTC)
    cache_status, cache, cache_dates = await _scan_cache(coordinator)
    scan = await _start_device_scan(coordinator)
    # Copied: the scan may still be adding to it.
    rows = dict(scan.rows)
    device = {key: value for key, (code, value) in rows.items() if code == 0}
    earlier = {
        key: value
        for key, (code, value) in coordinator.diagnostics_answers.items()
        if code == 0 and key not in rows
    }
    answers = coordinator.diagnostics_answers
    refused: dict[str, list[str]] = {}
    for (siid, piid), (code, _value) in sorted(answers.items()):
        if code != 0:
            refused.setdefault(str(code), []).append(f"{siid}.{piid}")
    return {
        "at": at.isoformat(timespec="seconds"),
        "cache": {
            "status": cache_status,
            "props": _props(cache),
            # When the cloud last saved each value: an old date, a stale value.
            "updated": _props(cache_dates),
            "changed_since_last_download": _changes_since_last_scan(
                coordinator, "cache", at, cache
            ),
        },
        "device": {
            # "still running": download again two minutes later to get the rest.
            "status": scan.status,
            "request_codes": dict(scan.requests),
            "props": _props(device),
            # Not answered this time, but in an earlier download.
            "earlier_props": _props(earlier),
            # Result code: properties. The vacuum answered that it cannot read them.
            "refused": refused,
            "no_answer": [
                f"{siid}.{piid}"
                for siid, piid in sorted(DEVICE_SCAN_KEYS)
                if (siid, piid) not in answers
            ],
            "changed_since_last_download": _changes_since_last_scan(
                coordinator, "device", at, device
            ),
        },
    }


async def _read_app_settings(coordinator: Any) -> None:
    """Remember which settings the app shows for this model, or why it failed."""
    try:
        found = await coordinator.api.get_app_settings(coordinator.model)
    except DreameAPIError as err:
        coordinator.app_settings = {"status": str(err)}
    except Exception as err:  # noqa: BLE001 - the file is still useful without it
        coordinator.app_settings = {"status": type(err).__name__}
    else:
        coordinator.app_settings = (
            {"status": "complete", **found}
            if found
            else {"status": "nothing for this model on this server"}
        )


def _start_app_settings(coordinator: Any) -> None:
    """Read the app's settings of the model alongside the scan, until it works."""
    task = coordinator.app_settings_task
    if task is not None and not task.done():
        return
    if (coordinator.app_settings or {}).get("status") == "complete":
        return
    coordinator.app_settings = None
    coordinator.app_settings_task = coordinator._start_background(
        _read_app_settings(coordinator), "dreame_diagnostics_app_settings"
    )


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DreameWetDryConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    # Read during the scan, and never waited for longer than a full scan.
    deadline = time.monotonic() + SCAN_CACHE_TIMEOUT + SCAN_DEVICE_WAIT
    _start_app_settings(coordinator)
    scan = await async_scan(coordinator)
    if (task := coordinator.app_settings_task) is not None and not task.done():
        await asyncio.wait({task}, timeout=max(0, deadline - time.monotonic()))
    result = build_diagnostics(coordinator, entry.data, entry.options)
    # Which settings the Dreamehome app shows for this model.
    result["app"] = redact(coordinator.app_settings or {"status": "still running"})
    result["scan"] = scan
    return result
