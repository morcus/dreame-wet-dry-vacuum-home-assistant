"""Persistent MQTT client for the Dreame wet & dry vacuum real-time state.

The device publishes property changes to its own Dreame MQTT broker (its
bindDomain); accounts receive them from their region's app broker, see
app_broker_host(). We subscribe to /status/{did}/{uid}/{model}/{region}/ there
and maintain a live dict of {(siid, piid): value}. Commands/RPC are NOT
supported by this model, so this client is receive-only.
"""
from __future__ import annotations

import json
import logging
import random
import re
import ssl
import threading
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

_LOGGER = logging.getLogger(__name__)

# The Dreame brokers present a certificate issued by Dreame's private CA, so
# validation against the public store is impossible. We pin that CA (bundled
# below, extracted from the live broker chain) and keep full certificate-chain
# and hostname verification enabled.
CA_CERT_FILE = Path(__file__).parent / "dreame_mqtt_ca.pem"

# Number of recent MQTT messages kept for the diagnostics download. Changing a
# few settings in the Dreamehome app sends one message per change, so this
# covers several minutes of manual testing.
HISTORY_SIZE = 100

# Number of recent values kept for each property. Unlike the history above, a
# running cycle (progress, battery, wear) cannot push the settings out of it.
CHANGES_PER_PROPERTY = 10

# Number of recent messages kept, as their structure only, when they hold no
# property change this client understands.
IGNORED_SIZE = 10

# In the structure of an ignored message, these keys keep their value (they
# name a property, an action or a method, never an account or a device).
_SHAPE_VALUE_KEYS = frozenset({"method", "siid", "piid", "aiid", "eiid", "code"})
_SHAPE_SAFE_TEXT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,39}$")
_SHAPE_SAFE_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
_SHAPE_MAX_DEPTH = 6
_SHAPE_MAX_ITEMS = 3

# Delay before connecting again after a refused subscription, doubled each time.
RETRY_MIN_DELAY = 10
RETRY_MAX_DELAY = 600


def app_broker_host(host: str) -> str:
    """Return the broker that serves accounts, given the device's own broker.

    The device record names the broker the vacuum connects to, for example
    10000.mt.eu.iot.dreame.tech. Since December 2026 that one still accepts an
    account's connection and subscription but sends it nothing: the Dreamehome
    app uses app.mt.eu.iot.dreame.tech. An unknown host name is left unchanged.
    """
    shard, _, rest = host.partition(".")
    return f"app.{rest}" if shard.isdigit() and rest.startswith("mt.") else host


def message_shape(data: Any, depth: int = 0) -> Any:
    """Describe a decoded MQTT payload without its values.

    Values become their type name; dict keys are kept only when they look like
    field names (a key made of an id becomes "<key>"); lists keep their length
    and the shape of their first items. Only small numbers and names under
    _SHAPE_VALUE_KEYS are kept, since they identify a property, not a person.
    """
    if depth >= _SHAPE_MAX_DEPTH:
        return "..."
    if isinstance(data, dict):
        shape: dict[str, Any] = {}
        for key, value in data.items():
            name = str(key)
            if not _SHAPE_SAFE_KEY.match(name) or name.lower() in {"did", "uid", "mac", "sn"}:
                name = "<key>"
            if name in _SHAPE_VALUE_KEYS and _is_safe_value(value):
                shape[name] = value
            else:
                shape[name] = message_shape(value, depth + 1)
        return shape
    if isinstance(data, list):
        return {
            "list": len(data),
            "items": [message_shape(item, depth + 1) for item in data[:_SHAPE_MAX_ITEMS]],
        }
    if data is None:
        return "null"
    return type(data).__name__


def _is_safe_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 0 <= value < 100000
    return isinstance(value, str) and bool(_SHAPE_SAFE_TEXT.match(value))


def _make_ssl_context() -> ssl.SSLContext:
    """SSL context pinned to Dreame's private CA, hostname check enabled."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # CERT_REQUIRED + check_hostname
    ctx.load_verify_locations(cafile=str(CA_CERT_FILE))
    # Dreame's CA certs lack the AuthorityKeyIdentifier extension, which the
    # strict validation some Python builds enable by default rejects.
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


class DreameMqttClient:
    """Receive-only MQTT client maintaining the device's live property state."""

    def __init__(
        self,
        uid: str,
        access_token: str,
        device_id: str,
        model: str,
        bind_domain: str,
        on_update: Callable[[dict[tuple[int, int], Any]], None],
        region: str = "eu",
    ) -> None:
        self._uid = uid
        self._token = access_token
        self._did = device_id
        self._model = model
        host, _, port = bind_domain.partition(":")
        self._host = app_broker_host(host)
        self._port = int(port or 19973)
        self._region = region
        self._on_update = on_update
        self._client: mqtt.Client | None = None
        # Serializes start, stop and the retry after a refused subscription.
        # Never taken by the paho network thread, which stop() waits for.
        self._lifecycle_lock = threading.Lock()
        self._stopped = False
        self._retry_timer: threading.Timer | None = None
        self._refusals = 0
        self.state: dict[tuple[int, int], Any] = {}
        self.connected = False
        # Recent property changes, oldest first, as (UTC time, changes). Filled
        # by the paho network thread and read from the event loop, hence the
        # lock.
        self._history: deque[tuple[datetime, dict[tuple[int, int], Any]]] = deque(
            maxlen=HISTORY_SIZE
        )
        # Latest distinct values of each property, oldest first (same lock).
        self._prop_changes: dict[tuple[int, int], deque[tuple[datetime, Any]]] = {}
        self._history_lock = threading.Lock()
        # Counters for the diagnostics: they tell "nothing arrives" apart from
        # "messages arrive in a format this client does not understand".
        self.connections = 0
        self.subscription: list[str] = []
        self.messages_received = 0
        self.last_message_at: datetime | None = None
        self._ignored: deque[tuple[datetime, Any]] = deque(maxlen=IGNORED_SIZE)

    @property
    def host(self) -> str:
        """Return the host name of the broker in use."""
        return self._host

    @property
    def topic(self) -> str:
        return f"/status/{self._did}/{self._uid}/{self._model}/{self._region}/"

    def recent_changes(self) -> list[tuple[datetime, dict[tuple[int, int], Any]]]:
        """Return the recent property changes, oldest first."""
        with self._history_lock:
            return [(at, dict(changes)) for at, changes in self._history]

    def property_changes(self) -> dict[tuple[int, int], list[tuple[datetime, Any]]]:
        """Return the latest distinct values of each property, oldest first."""
        with self._history_lock:
            return {key: list(values) for key, values in self._prop_changes.items()}

    def _record_changes(self, changes: dict[tuple[int, int], Any]) -> None:
        now = datetime.now(UTC)
        with self._history_lock:
            self._history.append((now, dict(changes)))
            for key, value in changes.items():
                values = self._prop_changes.setdefault(
                    key, deque(maxlen=CHANGES_PER_PROPERTY)
                )
                if not values or values[-1][1] != value:
                    values.append((now, value))

    def ignored_messages(self) -> list[tuple[datetime, Any]]:
        """Return the structure of recent messages without a property change."""
        with self._history_lock:
            return list(self._ignored)

    def _record_ignored(self, shape: Any) -> None:
        with self._history_lock:
            self._ignored.append((datetime.now(UTC), shape))

    def update_token(self, access_token: str) -> None:
        """Refresh the token used as MQTT password for future reconnects."""
        if access_token == self._token:
            return
        self._token = access_token
        if self._client:
            self._client.username_pw_set(self._uid, access_token)

    def start(self) -> None:
        """Connect in the background.

        Does blocking I/O (SSL context, CA file) — call from an executor.
        """
        with self._lifecycle_lock:
            self._stopped = False
            self._open()

    def _open(self) -> None:
        cid = "p_" + "".join(random.choices("0123456789abcdef", k=16))
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=cid, protocol=mqtt.MQTTv311
        )
        client.username_pw_set(self._uid, self._token)
        client.tls_set_context(_make_ssl_context())
        client.reconnect_delay_set(min_delay=5, max_delay=120)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_subscribe = self._on_subscribe
        client.on_disconnect = self._on_disconnect
        self._client = client
        client.connect_async(self._host, self._port, keepalive=60)
        client.loop_start()
        _LOGGER.debug(
            "Dreame MQTT client started (model=%s, region=%s)",
            self._model,
            self._region,
        )

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stopped = True
            if self._retry_timer:
                self._retry_timer.cancel()
                self._retry_timer = None
            self._close()

    def _retry(self) -> None:
        """Connect again, on a timer thread, after a refused subscription."""
        with self._lifecycle_lock:
            if self._stopped:
                return
            self._close()
            self._open()

    def _close(self) -> None:
        if self._client:
            # Disconnect while the network loop still runs, so the DISCONNECT
            # packet is actually sent, then stop the loop thread.
            try:
                self._client.disconnect()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Dreame MQTT disconnect failed: %s", err)
            self._client.loop_stop()
            self._client = None
        self.connected = False

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            _LOGGER.warning("Dreame MQTT connect failed: %s", reason_code)
            return
        self.connected = True
        self.connections += 1
        self.subscription = []
        client.subscribe(self.topic)
        _LOGGER.info(
            "Dreame MQTT connected (model=%s, region=%s)",
            self._model,
            self._region,
        )

    def _on_subscribe(self, client, userdata, mid, reason_code_list, properties) -> None:
        # A connected client whose subscription the broker refused receives
        # nothing: keep the broker's answer for the diagnostics.
        self.subscription = [str(code) for code in reason_code_list]
        if self._retry_timer:
            self._retry_timer.cancel()
            self._retry_timer = None
        if not any(code.is_failure for code in reason_code_list):
            self._refusals = 0
            return
        # Some of the servers behind the EU broker refuse a subscription that
        # the others accept: a new connection may reach another one.
        delay = min(RETRY_MIN_DELAY * 2 ** min(self._refusals, 10), RETRY_MAX_DELAY)
        self._refusals += 1
        _LOGGER.log(
            logging.WARNING if self._refusals == 1 else logging.DEBUG,
            "Dreame MQTT subscription refused: %s; retrying in %s seconds",
            self.subscription,
            delay,
        )
        timer = threading.Timer(delay, self._retry)
        timer.daemon = True
        self._retry_timer = timer
        timer.start()

    def _on_disconnect(
        self, client, userdata, disconnect_flags, reason_code, properties
    ) -> None:
        self.connected = False
        _LOGGER.debug("Dreame MQTT disconnected: %s", reason_code)

    def _on_message(self, client, userdata, msg) -> None:
        self.messages_received += 1
        self.last_message_at = datetime.now(UTC)
        try:
            payload = msg.payload.decode("utf-8", "replace")
            data = json.loads(payload)
        except (ValueError, UnicodeDecodeError):
            self._record_ignored({"invalid_json": len(msg.payload or b"")})
            return
        # Ignore payload shapes we do not understand instead of raising in the
        # paho network thread, but keep their structure for the diagnostics.
        if not isinstance(data, dict):
            self._record_ignored(message_shape(data))
            return
        nested = data.get("data")
        params = (nested.get("params") if isinstance(nested, dict) else None) or data.get("params") or []
        if not isinstance(params, list):
            self._record_ignored(message_shape(data))
            return
        changed: dict[tuple[int, int], Any] = {}
        for item in params:
            if not isinstance(item, dict) or "siid" not in item or "piid" not in item:
                continue
            value = item.get("value")
            if value is None:
                continue
            raw_siid, raw_piid = item["siid"], item["piid"]
            if isinstance(raw_siid, bool) or isinstance(raw_piid, bool):
                continue
            try:
                siid, piid = int(raw_siid), int(raw_piid)
            except (TypeError, ValueError):
                continue
            if (isinstance(raw_siid, float) and raw_siid != siid) or (
                isinstance(raw_piid, float) and raw_piid != piid
            ):
                continue
            key = (siid, piid)
            self.state[key] = value
            changed[key] = value
        if not changed:
            self._record_ignored(message_shape(data))
        if changed:
            self._record_changes(changed)
            if _LOGGER.isEnabledFor(logging.DEBUG):
                # Property numbers and values only (no ids): helps map new models.
                _LOGGER.debug(
                    "MQTT props %s",
                    {
                        f"{siid}.{piid}": "**REDACTED**" if (siid, piid) == (1, 5) else val
                        for (siid, piid), val in changed.items()
                    },
                )
            try:
                # Only the properties in this message: re-sending everything
                # ever received would overwrite newer values set through HA
                # or the HTTP poll with stale MQTT ones.
                self._on_update(changed)
            except Exception:
                _LOGGER.exception("Error in MQTT update callback")
