"""Tests for the MQTT client message handling and token refresh (no network)."""
import json
import logging
from datetime import UTC, timedelta

import pytest

from custom_components.dreame_wet_dry_vacuum import dreame_mqtt
from custom_components.dreame_wet_dry_vacuum.dreame_mqtt import (
    CHANGES_PER_PROPERTY,
    HISTORY_SIZE,
    IGNORED_SIZE,
    DreameMqttClient,
    app_broker_host,
    message_shape,
)


class FakeMsg:
    def __init__(self, payload) -> None:
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


def make_client(updates: list) -> DreameMqttClient:
    return DreameMqttClient(
        uid="UID1",
        access_token="token-1",
        device_id="-12345678",
        model="dreame.hold.w2306e",
        bind_domain="10000.mt.eu.iot.dreame.tech:19973",
        on_update=updates.append,
    )


class TestOnMessage:
    def test_nested_data_params_payload(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg(
            {"data": {"params": [{"siid": 2, "piid": 1, "value": 7}]}}
        ))
        assert client.state == {(2, 1): 7}
        assert updates == [{(2, 1): 7}]

    def test_top_level_params_payload(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 3, "piid": 1, "value": 100}]}
        ))
        assert client.state == {(3, 1): 100}

    def test_state_accumulates_but_only_the_delta_is_reported(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": 7}]}
        ))
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 3, "piid": 1, "value": 99}]}
        ))
        assert client.state == {(2, 1): 7, (3, 1): 99}
        assert updates[-1] == {(3, 1): 99}

    def test_invalid_json_is_ignored(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg(b"not json"))
        assert client.state == {}
        assert updates == []

    def test_items_without_siid_piid_are_skipped(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2}, "garbage", {"siid": 4, "piid": 1, "value": 0}]}
        ))
        assert client.state == {(4, 1): 0}

    def test_callback_exception_does_not_propagate(self):
        client = DreameMqttClient(
            uid="u", access_token="t", device_id="d", model="m",
            bind_domain="h:19973",
            on_update=lambda state: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": 7}]}
        ))  # must not raise
        assert client.state == {(2, 1): 7}


class RecordingPahoClient:
    def __init__(self) -> None:
        self.creds: list[tuple[str, str]] = []

    def username_pw_set(self, username, password) -> None:
        self.creds.append((username, password))


class TestUpdateToken:
    def test_before_start_only_stores_token(self):
        client = make_client([])
        client.update_token("token-2")
        assert client._token == "token-2"  # no paho client yet, no crash

    def test_after_start_refreshes_paho_credentials(self):
        client = make_client([])
        client._client = RecordingPahoClient()
        client.update_token("token-2")
        assert client._client.creds == [("UID1", "token-2")]

    def test_same_token_is_a_noop(self):
        client = make_client([])
        client._client = RecordingPahoClient()
        client.update_token("token-1")  # unchanged
        assert client._client.creds == []


class TestTopic:
    def test_topic_format(self):
        client = make_client([])
        assert client.topic == "/status/-12345678/UID1/dreame.hold.w2306e/eu/"

    def test_default_port_when_missing(self):
        client = DreameMqttClient(
            uid="u", access_token="t", device_id="d", model="m",
            bind_domain="host-only", on_update=lambda s: None,
        )
        assert client._port == 19973


class TestRobustness:
    """Adapted from #8 (FiraSenax)."""

    def test_unexpected_json_shapes_are_ignored(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg([]))
        client._on_message(None, None, FakeMsg({"data": []}))
        client._on_message(None, None, FakeMsg({"params": {"siid": 2}}))
        assert client.state == {}
        assert updates == []

    def test_disconnect_precedes_loop_stop(self):
        events = []

        class FakePahoClient:
            def disconnect(self):
                events.append("disconnect")

            def loop_stop(self):
                events.append("loop_stop")

        client = make_client([])
        client._client = FakePahoClient()
        client.stop()
        assert events == ["disconnect", "loop_stop"]
        assert client._client is None


class TestDeltaUpdates:
    def test_callback_receives_only_this_message_properties(self):
        """Re-sending old values would overwrite newer ones set via HA or HTTP."""
        updates: list = []
        client = make_client(updates)
        client._on_message(None, None, FakeMsg({"params": [{"siid": 23, "piid": 1, "value": 0}]}))
        client._on_message(None, None, FakeMsg({"params": [{"siid": 3, "piid": 1, "value": 90}]}))
        assert updates == [{(23, 1): 0}, {(3, 1): 90}]
        assert client.state == {(23, 1): 0, (3, 1): 90}

    def test_ignores_missing_or_null_values_and_non_int_ids(self):
        updates: list = []
        client = make_client(updates)
        client._on_message(
            None,
            None,
            FakeMsg(
                {
                    "params": [
                        {"siid": 2, "piid": 1},
                        {"siid": 2, "piid": 1, "value": None},
                        {"siid": "bad", "piid": 1, "value": 5},
                        {"siid": [2], "piid": 1, "value": 5},
                        {"siid": True, "piid": 1, "value": 5},
                        {"siid": 2.5, "piid": 1, "value": 5},
                        {"siid": "3", "piid": "1", "value": 77},
                    ]
                }
            ),
        )
        assert client.state == {(3, 1): 77}
        assert updates == [{(3, 1): 77}]

    def test_stop_clears_connected_flag(self):
        class FakePahoClient:
            def disconnect(self):
                raise RuntimeError("already closed")

            def loop_stop(self):
                pass

        client = make_client([])
        client._client = FakePahoClient()
        client.connected = True
        client.stop()
        assert client.connected is False
        assert client._client is None

    def test_on_message_debug_logs_only_property_numbers_and_values(self, caplog):
        client = make_client([])
        with caplog.at_level(
            logging.DEBUG,
            logger="custom_components.dreame_wet_dry_vacuum.dreame_mqtt",
        ):
            client._on_message(
                None,
                None,
                FakeMsg({"params": [{"siid": 2, "piid": 1, "value": 4}]}),
            )
        assert "MQTT props {'2.1': 4}" in caplog.text
        for secret in ("UID1", "token-1", "-12345678"):
            assert secret not in caplog.text

    def test_on_message_debug_redacts_serial_number_prop(self, caplog):
        updates = []
        client = make_client(updates)
        with caplog.at_level(
            logging.DEBUG,
            logger="custom_components.dreame_wet_dry_vacuum.dreame_mqtt",
        ):
            client._on_message(
                None,
                None,
                FakeMsg(
                    {
                        "params": [
                            {"siid": 1, "piid": 5, "value": "SN-SECRET-12345"},
                            {"siid": 2, "piid": 1, "value": 4},
                        ]
                    }
                ),
            )
        assert "SN-SECRET-12345" not in caplog.text
        assert "'1.5': '**REDACTED**'" in caplog.text
        assert updates == [{(1, 5): "SN-SECRET-12345", (2, 1): 4}]

    def test_on_connect_subscribes_topic_without_logging_ids(self, caplog):
        subscribed = []
        fake_paho = type(
            "FakePaho", (), {"subscribe": lambda self, topic: subscribed.append(topic)}
        )()
        reason_ok = type("ReasonCode", (), {"is_failure": False})()
        client = make_client([])
        with caplog.at_level(
            logging.DEBUG,
            logger="custom_components.dreame_wet_dry_vacuum.dreame_mqtt",
        ):
            client._on_connect(fake_paho, None, None, reason_ok, None)
        assert subscribed == [client.topic]
        assert client.connected is True
        for secret in ("UID1", "token-1", "-12345678"):
            assert secret not in caplog.text

    def test_start_never_logs_ids(self, monkeypatch, caplog):
        import custom_components.dreame_wet_dry_vacuum.dreame_mqtt as mqtt_mod

        class DummyPaho:
            def __init__(self, *args, **kwargs):
                pass

            def username_pw_set(self, *args, **kwargs):
                pass

            def tls_set_context(self, *args, **kwargs):
                pass

            def reconnect_delay_set(self, *args, **kwargs):
                pass

            def connect_async(self, *args, **kwargs):
                pass

            def loop_start(self):
                pass

        monkeypatch.setattr(mqtt_mod.mqtt, "Client", DummyPaho)
        monkeypatch.setattr(mqtt_mod, "_make_ssl_context", lambda: object())
        client = make_client([])
        with caplog.at_level(
            logging.DEBUG,
            logger="custom_components.dreame_wet_dry_vacuum.dreame_mqtt",
        ):
            client.start()
        for secret in ("UID1", "token-1", "-12345678"):
            assert secret not in caplog.text


class TestRecentChanges:
    def test_changes_are_kept_in_order_with_a_utc_time(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 1, "piid": 8, "value": 4}]}
        ))
        client._on_message(None, None, FakeMsg(
            {"params": [
                {"siid": 16, "piid": 7, "value": 3},
                {"siid": 1, "piid": 8, "value": 6},
            ]}
        ))
        history = client.recent_changes()
        assert [changes for _, changes in history] == [
            {(1, 8): 4},
            {(16, 7): 3, (1, 8): 6},
        ]
        first, second = (at for at, _ in history)
        assert first.utcoffset() == timedelta(0)
        assert first <= second

    def test_messages_without_property_changes_are_not_kept(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg(b"not json"))
        client._on_message(None, None, FakeMsg({"params": [{"siid": 2}]}))
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": None}]}
        ))
        assert client.recent_changes() == []

    def test_history_is_bounded_and_keeps_the_newest(self):
        client = make_client([])
        for value in range(HISTORY_SIZE + 5):
            client._on_message(None, None, FakeMsg(
                {"params": [{"siid": 3, "piid": 1, "value": value}]}
            ))
        history = client.recent_changes()
        assert len(history) == HISTORY_SIZE
        assert history[0][1] == {(3, 1): 5}
        assert history[-1][1] == {(3, 1): HISTORY_SIZE + 4}

    def test_returned_history_is_a_copy(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": 7}]}
        ))
        client.recent_changes()[0][1][(2, 1)] = 99
        assert client.recent_changes()[0][1] == {(2, 1): 7}

    def test_kept_even_when_the_callback_fails(self):
        client = DreameMqttClient(
            uid="u", access_token="t", device_id="d", model="m",
            bind_domain="h:19973",
            on_update=lambda state: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": 7}]}
        ))
        assert [changes for _, changes in client.recent_changes()] == [{(2, 1): 7}]


class TestMessageStats:
    def test_every_message_is_counted(self):
        client = make_client([])
        assert client.messages_received == 0
        assert client.last_message_at is None
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": 7}]}
        ))
        client._on_message(None, None, FakeMsg(b"not json"))
        assert client.messages_received == 2
        assert client.last_message_at is not None

    def test_understood_messages_are_not_ignored(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg(
            {"params": [{"siid": 2, "piid": 1, "value": 7}]}
        ))
        assert client.ignored_messages() == []

    def test_unknown_format_keeps_its_structure_without_values(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg({
            "id": 123456789,
            "did": "-12345678",
            "method": "properties_changed",
            "data": {"props": {"2.1": 7}, "uid": "UID1", "mac": "AA:BB:CC:DD:EE:FF"},
        }))
        ((_, shape),) = client.ignored_messages()
        assert shape == {
            "id": "int",
            "<key>": "str",
            "method": "properties_changed",
            "data": {"props": {"<key>": "int"}, "<key>": "str"},
        }
        dump = json.dumps(shape)
        for secret in ("123456789", "-12345678", "UID1", "AA:BB:CC:DD:EE:FF"):
            assert secret not in dump

    def test_params_without_a_change_are_ignored_with_their_ids(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg(
            {"method": "event_occured", "params": [{"siid": 4, "eiid": 1, "arguments": []}]}
        ))
        ((_, shape),) = client.ignored_messages()
        assert shape == {
            "method": "event_occured",
            "params": {
                "list": 1,
                "items": [{"siid": 4, "eiid": 1, "arguments": {"list": 0, "items": []}}],
            },
        }

    def test_invalid_json_and_non_dict_payloads(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg(b"not json"))
        client._on_message(None, None, FakeMsg([1, "x"]))
        shapes = [shape for _, shape in client.ignored_messages()]
        assert shapes == [{"invalid_json": 8}, {"list": 2, "items": ["int", "str"]}]

    def test_ignored_messages_are_bounded(self):
        client = make_client([])
        for _ in range(IGNORED_SIZE + 3):
            client._on_message(None, None, FakeMsg({"other": 1}))
        assert len(client.ignored_messages()) == IGNORED_SIZE
        assert client.messages_received == IGNORED_SIZE + 3

    def test_only_safe_values_are_kept(self):
        assert message_shape({"method": "a b c"}) == {"method": "str"}
        assert message_shape({"code": 123456789}) == {"code": "int"}
        assert message_shape({"siid": True}) == {"siid": "bool"}
        assert message_shape({"value": None, "x": 1.5}) == {"value": "null", "x": "float"}
        deep: dict = {}
        node = deep
        for _ in range(10):
            node["a"] = {}
            node = node["a"]
        assert "..." in json.dumps(message_shape(deep))


class TestSubscription:
    def test_connect_counts_and_subscription_answer_is_kept(self):
        from paho.mqtt.reasoncodes import ReasonCode

        class FakeClient:
            def __init__(self) -> None:
                self.topics: list = []

            def subscribe(self, topic):
                self.topics.append(topic)

        client = make_client([])
        fake = FakeClient()
        client._on_connect(fake, None, None, ReasonCode(2, identifier=0), None)
        assert client.connections == 1
        assert fake.topics == [client.topic]
        client._on_subscribe(fake, None, 1, [ReasonCode(9, identifier=0)], None)
        assert client.subscription == ["Granted QoS 0"]

    def test_refused_subscription_is_logged(self, caplog):
        from paho.mqtt.reasoncodes import ReasonCode

        client = make_client([])
        with caplog.at_level(logging.WARNING):
            client._on_subscribe(None, None, 1, [ReasonCode(9, identifier=0x80)], None)
        client.stop()
        assert client.subscription == ["Unspecified error"]
        assert "subscription refused" in caplog.text


@pytest.mark.parametrize(
    ("device_host", "expected"),
    [
        ("10000.mt.eu.iot.dreame.tech", "app.mt.eu.iot.dreame.tech"),
        ("20001.mt.us.iot.dreame.tech", "app.mt.us.iot.dreame.tech"),
        ("app.mt.eu.iot.dreame.tech", "app.mt.eu.iot.dreame.tech"),
        # Not the known layout: used as given.
        ("eu.iot.dreame.tech", "eu.iot.dreame.tech"),
        ("192.168.1.20", "192.168.1.20"),
        ("mqtt.local", "mqtt.local"),
        ("host", "host"),
    ],
)
def test_app_broker_host(device_host, expected):
    assert app_broker_host(device_host) == expected


def test_client_uses_the_app_broker_and_the_port_of_the_device():
    client = make_client([])
    assert (client.host, client._port) == ("app.mt.eu.iot.dreame.tech", 19973)


class TestRefusedSubscription:
    """Some servers of the EU broker refuse what the others accept."""

    @pytest.fixture
    def timers(self, monkeypatch):
        created: list = []

        class FakeTimer:
            def __init__(self, delay, function) -> None:
                self.delay, self.function = delay, function
                self.started = self.cancelled = False
                created.append(self)

            def start(self) -> None:
                self.started = True

            def cancel(self) -> None:
                self.cancelled = True

        monkeypatch.setattr(dreame_mqtt.threading, "Timer", FakeTimer)
        return created

    @staticmethod
    def _client(monkeypatch):
        client = make_client([])
        calls: list = []
        monkeypatch.setattr(client, "_open", lambda: calls.append("open"))
        monkeypatch.setattr(client, "_close", lambda: calls.append("close"))
        return client, calls

    @staticmethod
    def _answer(client, code):
        from paho.mqtt.reasoncodes import ReasonCode

        client._on_subscribe(None, None, 1, [ReasonCode(9, identifier=code)], None)

    def test_connects_again_after_a_refusal(self, timers, monkeypatch):
        client, calls = self._client(monkeypatch)
        client.start()
        self._answer(client, 0x80)
        assert [(t.delay, t.started) for t in timers] == [(10, True)]
        timers[0].function()
        assert calls == ["open", "close", "open"]

    def test_delay_grows_up_to_a_limit_and_restarts_after_success(
        self, timers, monkeypatch, caplog
    ):
        client, _ = self._client(monkeypatch)
        with caplog.at_level(logging.WARNING):
            for _ in range(20):
                self._answer(client, 0x80)
        assert [t.delay for t in timers[:8]] == [10, 20, 40, 80, 160, 320, 600, 600]
        assert timers[-1].delay == 600
        # One warning, not one per attempt.
        assert len(caplog.records) == 1
        self._answer(client, 0)
        assert len(timers) == 20
        self._answer(client, 0x80)
        assert timers[-1].delay == 10

    def test_a_pending_retry_is_dropped_once_accepted(self, timers, monkeypatch):
        client, _ = self._client(monkeypatch)
        self._answer(client, 0x80)
        # paho reconnected by itself before the delay: keep that connection.
        self._answer(client, 0)
        assert timers[0].cancelled
        assert len(timers) == 1

    def test_nothing_is_opened_after_stop(self, timers, monkeypatch):
        client, calls = self._client(monkeypatch)
        client.start()
        self._answer(client, 0x80)
        client.stop()
        assert timers[0].cancelled
        # The timer may already be running when stop() is called.
        timers[0].function()
        assert calls == ["open", "close"]


class TestPropertyChanges:
    def test_only_new_values_are_kept_for_each_property(self):
        client = make_client([])
        for value in (1, 1, 0, 0, 1):
            client._on_message(None, None, FakeMsg({"params": [{"siid": 1, "piid": 84, "value": value}]}))
        changes = client.property_changes()
        assert [value for _, value in changes[(1, 84)]] == [1, 0, 1]
        assert all(at.tzinfo is UTC for at, _ in changes[(1, 84)])

    def test_a_long_cycle_does_not_push_a_setting_out(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg({"params": [{"siid": 16, "piid": 7, "value": 4}]}))
        for progress in range(HISTORY_SIZE + 50):
            client._on_message(None, None, FakeMsg({"params": [{"siid": 1, "piid": 30, "value": progress}]}))
        assert not any((16, 7) in changes for _, changes in client.recent_changes())
        changes = client.property_changes()
        assert [value for _, value in changes[(16, 7)]] == [4]
        assert len(changes[(1, 30)]) == CHANGES_PER_PROPERTY
        assert changes[(1, 30)][-1][1] == HISTORY_SIZE + 49

    def test_returned_changes_are_a_copy(self):
        client = make_client([])
        client._on_message(None, None, FakeMsg({"params": [{"siid": 2, "piid": 1, "value": 4}]}))
        client.property_changes()[(2, 1)].clear()
        assert len(client.property_changes()[(2, 1)]) == 1
