"""Tests for the cloud API client (fake aiohttp session, no network)."""
import asyncio
import io
import json
import zipfile
from urllib.parse import urlsplit

import pytest

from custom_components.dreame_wet_dry_vacuum import api as api_module
from custom_components.dreame_wet_dry_vacuum.api import (
    AUTO_REGION_ORDER,
    DreameAPI,
    DreameAPIError,
    DreameAuthError,
    _compute_rlc,
    _md5_password,
    _parse_prop_value,
)
from custom_components.dreame_wet_dry_vacuum.const import REGIONS

TOKEN_OK = {"access_token": "token-1", "uid": "UID1", "expires_in": 7200}


def assert_secure_origin(url: str, hostname: str) -> None:
    """Check the parsed URL origin instead of matching a hostname substring."""
    parts = urlsplit(url)
    assert parts.scheme == "https"
    assert parts.hostname == hostname
    assert parts.port == 13267
    assert parts.username is None
    assert parts.password is None


class FakeResponse:
    def __init__(self, status: int, body):
        self.status = status
        self._body = body

    async def json(self, content_type=None):
        return self._body

    async def text(self):
        return json.dumps(self._body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSession:
    """Routes POSTs to a handler(url, kwargs) -> FakeResponse."""

    closed = False

    def __init__(self, handler):
        self._handler = handler
        self.calls: list[str] = []
        self.close_called = False

    def post(self, url, **kwargs):
        self.calls.append(url)
        return self._handler(url, kwargs)

    async def close(self):
        self.close_called = True


def run(coro):
    return asyncio.run(coro)


class TestHelpers:
    def test_parse_prop_value_int(self):
        assert _parse_prop_value("0") == 0
        assert _parse_prop_value("-5") == -5

    def test_parse_prop_value_list(self):
        assert _parse_prop_value("[81]") == [81]

    def test_parse_prop_value_passthrough(self):
        assert _parse_prop_value("abc") == "abc"
        assert _parse_prop_value(7) == 7
        assert _parse_prop_value(None) is None
        # json can't parse these; stay strings
        assert _parse_prop_value("0123") == "0123"
        assert _parse_prop_value("12.5") == "12.5"

    def test_md5_password_is_salted_and_stable(self):
        h = _md5_password("secret")
        assert h == _md5_password("secret")
        assert len(h) == 32
        import hashlib

        assert h != hashlib.md5(b"secret").hexdigest()

    def test_compute_rlc_one_aes_block(self):
        rlc = _compute_rlc("eu")
        assert len(rlc) == 32  # 16-byte block, hex-encoded
        assert rlc == _compute_rlc("eu")
        assert rlc != _compute_rlc("cn")
        assert rlc != _compute_rlc("eu", "IL")
        assert _compute_rlc("eu", "il") == _compute_rlc("eu", "IL")


class TestErrorsHideTheReply:
    """Errors reach the log, which users attach to public issues."""

    REPLY = {  # noqa: RUF012 -- read-only test data
        "code": 10007, "msg": "secret-msg", "uid": "secret-uid",
        "email": "secret@example.invalid", "refresh_token": "secret-token",
        "did": "secret-did",
    }

    def _error(self, handler, call) -> DreameAPIError:
        api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
        with pytest.raises(DreameAPIError) as caught:
            run(call(api))
        assert "secret" not in str(caught.value)
        return caught.value

    @pytest.mark.parametrize(
        ("status", "is_auth_error"),
        [(200, True), (400, True), (401, True), (403, True), (429, False), (500, False)],
    )
    def test_login(self, status, is_auth_error):
        err = self._error(
            lambda url, kw: FakeResponse(status, self.REPLY), lambda api: api.login()
        )
        assert isinstance(err, DreameAuthError) is is_auth_error
        # The codes are kept: they are what helps to find the cause.
        assert f"({status}, cloud code 10007)" in str(err)

    def test_request(self):
        def handler(url, kw):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            return FakeResponse(500, self.REPLY)

        err = self._error(handler, lambda api: api.get_devices())
        assert str(err) == "Request failed (500, cloud code 10007)"

    @pytest.mark.parametrize(
        "body",
        ["secret", ["secret"], None, {"code": "secret"}, {"code": True}, {"msg": "secret"}],
    )
    def test_reply_without_a_numeric_code(self, body):
        err = self._error(
            lambda url, kw: FakeResponse(502, body), lambda api: api.login()
        )
        assert str(err) == "Login temporarily failed (502)"

    def test_code_sent_as_text(self):
        err = self._error(
            lambda url, kw: FakeResponse(500, {"code": "10007", "msg": "secret"}),
            lambda api: api.login(),
        )
        assert str(err) == "Login temporarily failed (500, cloud code 10007)"

    @pytest.mark.parametrize(
        "call",
        [
            lambda api: api.get_clean_statistics("secret-did", 64, 1, 0, 1, "UTC"),
            lambda api: api.get_clean_sessions("secret-did", 0, 1),
            lambda api: api.check_device_version("secret-did"),
        ],
    )
    def test_h15_extras(self, call):
        err = self._error(
            lambda url, kw: FakeResponse(
                200, TOKEN_OK if "oauth/token" in url else self.REPLY
            ),
            call,
        )
        assert "rejected (200, cloud code 10007)" in str(err)

    @pytest.mark.parametrize(
        "call",
        [
            lambda api: api.set_property("secret-did", 1, 3, 1),
            lambda api: api.set_h15_properties("secret-did", {(1, 3): 1}),
        ],
    )
    def test_refused_write_keeps_the_message_without_ids(self, call, caplog):
        def handler(url, kw):
            if "oauth/token" in url:
                return FakeResponse(200, {**TOKEN_OK, "uid": "secret-uid"})
            return FakeResponse(200, {
                "code": 50000, "data": None,
                "msg": "secret-did of secret-uid (secret-mail) is busy",
            })

        api = DreameAPI("secret-mail", "p", country="DE", session=FakeSession(handler))
        with caplog.at_level("DEBUG"):
            assert run(call(api)) is False
        assert "secret" not in caplog.text
        assert "50000" in caplog.text and "is busy" in caplog.text

    def test_reply_that_is_not_json(self):
        class HtmlResponse(FakeResponse):
            async def text(self):
                return "<html>secret</html>"

        err = self._error(
            lambda url, kw: HtmlResponse(503, None), lambda api: api.login()
        )
        assert str(err) == "Login temporarily failed (503)"


class TestLogin:
    def test_login_success_exposes_uid_and_token(self):
        seen = {}

        def handler(url, kw):
            seen["data"] = kw["data"]
            seen["headers"] = kw["headers"]
            return FakeResponse(200, TOKEN_OK)

        session = FakeSession(handler)
        api = DreameAPI("user", "pw", country="IL", session=session)
        run(api.login())
        assert api.access_token == "token-1"
        assert api.uid == "UID1"
        assert seen["data"]["country"] == "IL"
        assert seen["headers"]["dreame-rlc"] == _compute_rlc("eu", "IL")

    def test_auto_region_uses_country_bootstrap(self):
        seen = {}

        def handler(url, kw):
            seen["url"] = url
            return FakeResponse(200, TOKEN_OK)

        api = DreameAPI("user", "pw", region="auto", country="US", session=FakeSession(handler))
        run(api.login())
        assert_secure_origin(seen["url"], "us.iot.dreame.tech")

    def test_login_response_region_switches_auto_backend(self):
        token = {**TOKEN_OK, "region": "sg"}
        session = FakeSession(lambda url, kw: FakeResponse(200, token))
        api = DreameAPI("user", "pw", region="auto", country="IL", session=session)
        run(api.login())
        assert api._region == "sg"
        assert api._base_url == "https://sg.iot.dreame.tech:13267"

    def test_region_selects_matching_cloud_host(self):
        seen = {}

        def handler(url, kw):
            seen["url"] = url
            return FakeResponse(200, TOKEN_OK)

        api = DreameAPI("user", "pw", region="us", country="US", session=FakeSession(handler))
        run(api.login())
        assert_secure_origin(seen["url"], "us.iot.dreame.tech")

    def test_unknown_region_is_rejected(self):
        with pytest.raises(ValueError):
            DreameAPI("user", "pw", region="unknown", country="IL", session=FakeSession(lambda u, k: FakeResponse(200, TOKEN_OK)))

    def test_login_rejected_raises_auth_error(self):
        session = FakeSession(
            lambda url, kw: FakeResponse(401, {"error": "unauthorized"})
        )
        api = DreameAPI("user", "bad", country="IL", session=session)
        with pytest.raises(DreameAuthError):
            run(api.login())

    def test_close_never_closes_shared_session(self):
        session = FakeSession(lambda url, kw: FakeResponse(200, TOKEN_OK))
        api = DreameAPI("user", "pw", country="IL", session=session)
        run(api.close())
        assert session.close_called is False


class TestAuthedRequests:
    @pytest.mark.parametrize("region", ["auto", "eu"])
    def test_device_listing_never_repeats_password_between_backends(self, region):
        tokens = []
        lists = []

        def handler(url, kwargs):
            if "oauth/token" in url:
                tokens.append(kwargs["data"])
                return FakeResponse(200, TOKEN_OK)
            lists.append(url)
            return FakeResponse(200, {"data": {"page": {"records": []}}})

        api = DreameAPI("user", "pw", region=region, country="IL", session=FakeSession(handler))
        assert run(api.get_devices()) == []
        first_count = len(lists)
        assert first_count > 1 if region == "auto" else first_count == 1
        assert run(api.get_devices()) == []
        assert len(lists) == first_count + 1
        assert len(tokens) == 1
        assert tokens[0]["country"] == "IL"

    def test_login_region_with_devices_does_not_probe_other_backends(self):
        lists = []

        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, {**TOKEN_OK, "region": "sg"})
            lists.append(url)
            return FakeResponse(200, {"data": {"page": {"records": [{"did": "saved"}]}}})

        api = DreameAPI("user", "pw", region="auto", country="IL", session=FakeSession(handler))
        assert run(api.get_devices()) == [{"did": "saved"}]
        assert len(lists) == 1
        assert lists[0].startswith("https://sg.iot.dreame.tech:")

    def test_found_region_is_reused_after_device_list_becomes_empty(self):
        found = False
        lists = []

        def handler(url, kwargs):
            nonlocal found
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            lists.append(url)
            if url.startswith("https://us.iot.dreame.tech:") and not found:
                found = True
                return FakeResponse(200, {"data": {"page": {"records": [{"did": "device"}]}}})
            return FakeResponse(200, {"data": {"page": {"records": []}}})

        api = DreameAPI("user", "pw", region="auto", country="IL", session=FakeSession(handler))
        assert run(api.get_devices()) == [{"did": "device"}]
        count = len(lists)
        assert run(api.get_devices()) == []
        assert len(lists) == count + 1
        assert lists[-1].startswith("https://us.iot.dreame.tech:")

    @pytest.mark.parametrize("body", [
        {}, {"data": None}, {"data": {"result": [{"code": 0, "value": -1}, {"code": 0}]}}, {"data": {"result": []}},
        {"data": {"result": [{"code": -1}, {"code": 0}]}},
        {"data": {"result": [{"siid": 24, "piid": 1, "code": 0}] * 2}},
    ])
    def test_h15_write_requires_acknowledgement_for_every_setting(self, body):
        session = FakeSession(lambda url, kw: FakeResponse(
            200, TOKEN_OK if "oauth/token" in url else body
        ))
        api = DreameAPI("u", "p", country="IL", session=session)
        assert not run(api.set_h15_properties("did", {(16, 1): 1, (16, 2): 2}))

    def test_h15_write_accepts_string_encoded_acknowledgement(self):
        def handler(url, kw):
            return FakeResponse(200, TOKEN_OK if "oauth/token" in url else {
                "data": {"code": "0", "result": [{
                    "siid": "16", "piid": "14", "code": "0",
                }]},
            })

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        assert run(api.set_h15_properties("did", {(16, 14): 30}))

    def test_h15_batch_write_uses_one_rpc_and_preserves_h14_single_write(self):
        calls = []

        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            params = kwargs["json"]["data"]["params"]
            calls.append(params)
            return FakeResponse(200, {"data": {"result": [
                {"siid": p["siid"], "piid": p["piid"], "code": 0} for p in params
            ]}})

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        assert run(api.set_h15_properties("did", {(16, 1): 1, (16, 2): 2}))
        assert calls == [[
            {"did": "did", "siid": 16, "piid": 1, "value": 1},
            {"did": "did", "siid": 16, "piid": 2, "value": 2},
        ]]
        assert run(api.set_property("did", 23, 1, 1))
        assert calls[-1] == [{"did": "did", "siid": 23, "piid": 1, "value": 1}]

    def test_set_h15_properties_rejected_row_never_logs_did(self, caplog):
        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            return FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "code": 0,
                        "result": [
                            {
                                "did": "secret-device-did-999",
                                "siid": 16,
                                "piid": 1,
                                "code": -4004,
                                "value": -1,
                            }
                        ],
                    },
                },
            )

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        with caplog.at_level("WARNING"):
            assert run(api.set_h15_properties("secret-device-did-999", {(16, 1): 1})) is False
        assert "secret-device-did-999" not in caplog.text
        assert "siid=16, piid=1, code=-4004" in caplog.text

    def test_login_and_unacked_set_h15_never_log_uid_or_did(self, caplog):
        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(
                    200,
                    {
                        "access_token": "tok-secret-xyz",
                        "uid": "uid-secret-777",
                        "expires_in": 3600,
                    },
                )
            return FakeResponse(
                200,
                {
                    "code": 50000,
                    "msg": "busy",
                    "did": "did-secret-888",
                    "data": None,
                },
            )

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        with caplog.at_level("DEBUG"):
            assert run(api.set_h15_properties("did-secret-888", {(16, 1): 1})) is False
        for secret in ("uid-secret-777", "tok-secret-xyz", "did-secret-888"):
            assert secret not in caplog.text
        assert "code=50000, msg=busy" in caplog.text

    def test_get_properties_normalizes_server_string_values_and_ids(self):
        def handler(url, kw):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            sent = kw["json"]["data"]["params"]
            assert sent == [{"did": "did", "siid": 16, "piid": 7}]
            return FakeResponse(200, {"data": {"result": [
                {"siid": "16", "piid": "7", "code": "0", "value": "4"},
                {"siid": "4", "piid": "5", "code": "0", "value": "[81]"},
            ]}})

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        assert run(api.get_properties("did", [{"siid": 16, "piid": 7}])) == [
            {"siid": 16, "piid": 7, "code": 0, "value": 4},
            {"siid": 4, "piid": 5, "code": 0, "value": [81]},
        ]

    @pytest.mark.parametrize("body", [{"data": None}, {}, {"data": {"result": None}}])
    def test_get_properties_handles_empty_sleeping_response(self, body):
        def handler(url, kwargs):
            return FakeResponse(200, TOKEN_OK if "oauth/token" in url else body)

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        assert run(api.get_properties("did", [{"siid": 1, "piid": 8}])) == []

    def test_get_properties_preserves_valid_h14_response(self):
        rows = [{"siid": 2, "piid": 1, "code": 0, "value": 16}]

        def handler(url, kwargs):
            body = TOKEN_OK if "oauth/token" in url else {"data": {"result": rows}}
            return FakeResponse(200, body)

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        assert run(api.get_properties("did", [{"siid": 2, "piid": 1}])) == rows

    def _handler(self, unauthorized_data_calls: int):
        """Token endpoint always succeeds; data endpoint 401s N times first."""
        state = {"data_calls": 0, "logins": 0}

        def handler(url, kwargs):
            if "oauth/token" in url:
                state["logins"] += 1
                return FakeResponse(200, TOKEN_OK)
            state["data_calls"] += 1
            if state["data_calls"] <= unauthorized_data_calls:
                return FakeResponse(401, {})
            return FakeResponse(
                200, {"data": {"page": {"records": [{"did": 1, "model": "m"}]}}}
            )

        return handler, state

    def test_get_devices_happy_path(self):
        handler, state = self._handler(unauthorized_data_calls=0)
        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        devices = run(api.get_devices())
        assert devices == [{"did": 1, "model": "m"}]
        assert state["logins"] == 1  # only the initial ensure-logged-in

    def test_401_triggers_single_relogin_then_succeeds(self):
        handler, state = self._handler(unauthorized_data_calls=1)
        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        devices = run(api.get_devices())
        assert devices == [{"did": 1, "model": "m"}]
        assert state["logins"] == 2  # initial + one re-login
        assert state["data_calls"] == 2

    def test_persistent_401_raises_instead_of_recursing(self):
        handler, state = self._handler(unauthorized_data_calls=99)
        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        with pytest.raises(DreameAPIError):
            run(api.get_devices())
        assert state["data_calls"] == 2  # exactly one retry, no infinite loop

    def test_get_status_props_parses_values(self):
        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            return FakeResponse(
                200,
                {
                    "data": [
                        {"key": "2.1", "value": "7", "updateDate": 1782000000000},
                        {"key": "4.5", "value": "[81]"},
                        {"key": "1.53", "value": None},
                        {"key": None, "value": "ignored"},
                        {"key": "9.9"},  # no value -> skipped
                    ]
                },
            )

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        props = run(api.get_status_props("did", ["2.1", "4.5", "1.53", "9.9"]))
        assert props == {"2.1": 7, "4.5": [81], "1.53": None}
        rows = run(api.get_status_rows("did", ["2.1", "4.5", "1.53", "9.9"]))
        assert rows == {"2.1": (7, 1782000000000), "4.5": ([81], None), "1.53": (None, None)}

    def test_get_device_snapshot_matches_did_as_string(self):
        record = {
            "did": -12345678,
            "battery": 100,
            "latestStatus": 7,
            "online": True,
            "model": "dreame.hold.w2306e",
            "deviceInfo": {"displayName": "H14 Pro"},
            "ver": "1.0",
            "mac": "aa:bb",
        }

        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            return FakeResponse(200, {"data": {"page": {"records": [record]}}})

        api = DreameAPI("u", "p", country="IL", session=FakeSession(handler))
        snap = run(api.get_device_snapshot("-12345678"))  # str vs int did
        assert snap["name"] == "H14 Pro"
        assert snap["battery"] == 100
        assert snap["online"] is True


@pytest.mark.parametrize("model", ["dreame.hold.w2449e", "dreame.hold.w2306e"])
def test_saved_device_uses_direct_info_when_cloud_list_is_empty(model):
    record = {"did": "saved", "model": model, "bindDomain": "mqtt.example", "online": True, "latestStatus": 7, "deviceInfo": None}
    def handler(url, kwargs):
        if "oauth/token" in url:
            return FakeResponse(200, {**TOKEN_OK, "region": "eu"})
        if url.endswith("/device/info"):
            assert kwargs["json"] == {"did": "saved"}
            return FakeResponse(200, {"code": 0, "success": True, "data": record})
        return FakeResponse(200, {"data": {"page": {"records": []}}})
    session = FakeSession(handler)
    api = DreameAPI("u", "p", region="auto", country="IL", session=session)
    assert run(api.get_device_record("saved")) == record
    assert run(api.get_device_snapshot("saved"))["online"] is True
    assert api._region == "eu"
    assert sum("oauth/token" in url for url in session.calls) == 1


@pytest.mark.parametrize("body", [
    {"code": 0, "data": {}},
    {"code": 0, "data": {"did": "other", "model": "dreame.hold.w2449e"}},
    {"code": 1, "data": {"did": "saved", "model": "dreame.hold.w2449e"}},
    {"code": 0, "success": False, "data": {"did": "saved", "model": "dreame.hold.w2449e"}},
])
def test_unresolved_saved_device_does_not_create_unknown_model(body):
    session = FakeSession(lambda url, kwargs: FakeResponse(200, TOKEN_OK if "oauth/token" in url else body))
    api = DreameAPI("u", "p", country="IL", session=session)
    with pytest.raises(DreameAPIError, match="could not be resolved"):
        run(api.get_device_record("saved", []))


@pytest.mark.parametrize("hint", [{"region": "eu"}, {"domain": "https://eu.iot.dreame.tech"}])
def test_empty_login_region_does_not_suppress_auto_discovery(hint):
    lists = []
    def handler(url, kwargs):
        if "oauth/token" in url:
            return FakeResponse(200, {**TOKEN_OK, **hint})
        lists.append(url)
        rows = [{"did": "saved", "model": "dreame.hold.w2449e"}] if url.startswith("https://sg.") else []
        return FakeResponse(200, {"data": {"page": {"records": rows}}})
    session = FakeSession(handler)
    api = DreameAPI("u", "p", region="auto", country="IL", session=session)
    assert run(api.get_devices())[0]["did"] == "saved"
    assert api._region == "sg"
    assert len(lists) == 2
    assert len([url for url in session.calls if "oauth/token" in url]) == 1
    assert api._country == "IL"
    assert run(api.get_devices())[0]["did"] == "saved"
    assert len(lists) == 3  # Confirmed server is reused.



@pytest.mark.parametrize("hint", [{"region": "eu"}, {"domain": "https://eu.iot.dreame.tech"}])
def test_relogin_after_token_expiry_keeps_the_discovered_backend(hint):
    """After ~2 h the token expires (401); the re-login hint must not move the
    client back to a backend where the device is not."""
    state = {"expired": False}

    def handler(url, kwargs):
        if "oauth/token" in url:
            return FakeResponse(200, {**TOKEN_OK, **hint})
        if state["expired"]:
            state["expired"] = False
            return FakeResponse(401, {})
        rows = [{"did": "saved", "model": "dreame.hold.w2306e"}] if url.startswith("https://sg.") else []
        return FakeResponse(200, {"data": {"page": {"records": rows}}})

    session = FakeSession(handler)
    api = DreameAPI("u", "p", region="auto", country="IL", session=session)
    assert run(api.get_devices())[0]["did"] == "saved"
    assert api.region == "sg"
    state["expired"] = True
    assert run(api.get_devices())[0]["did"] == "saved"
    assert api.region == "sg"
    assert sum("oauth/token" in url for url in session.calls) == 2


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, DreameAuthError), (401, DreameAuthError), (403, DreameAuthError),
     (429, DreameAPIError), (500, DreameAPIError), (502, DreameAPIError), (503, DreameAPIError)],
)
def test_only_explicit_login_rejections_require_reauthentication(status, error):
    """A Dreame outage must not ask the user to re-enter their password."""
    api = DreameAPI("u", "p", country="DE", session=FakeSession(lambda url, kw: FakeResponse(status, {"error": "x"})))
    with pytest.raises(DreameAPIError) as raised:
        run(api.login())
    assert type(raised.value) is error


class TestCommands:
    """The cloud may answer a command with "data": null (seen live on an H14 Pro
    when setting 23.1: the device applied the value, but HA raised AttributeError)."""

    @staticmethod
    def _api(body):
        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            return FakeResponse(200, body)

        return DreameAPI("u", "p", country="DE", session=FakeSession(handler))

    def test_set_property_null_data_does_not_raise(self):
        assert run(self._api({"code": 0, "data": None}).set_property("did", 23, 1, 1)) is True

    def test_set_property_checks_result_codes(self):
        ok = {"data": {"result": [{"siid": 23, "piid": 1, "code": 0}]}}
        rejected = {"data": {"result": [{"siid": 23, "piid": 1, "code": -4004}]}}
        assert run(self._api(ok).set_property("did", 23, 1, 1)) is True
        assert run(self._api(rejected).set_property("did", 23, 1, 1)) is False

    def test_set_property_top_level_error_is_rejected(self):
        error = {"code": 10007, "msg": "parameter error", "data": None}
        assert run(self._api(error).set_property("did", 23, 1, 1)) is False

    def test_set_property_unconfirmed_timeout_is_not_a_failure(self, caplog):
        """Seen on an H14 Pro while cleaning: the cloud answers 80001 (device did
        not confirm in time) but the device applies the command. Not an error."""
        timeout = {"code": 80001, "msg": "device may be offline, command timed out", "data": None}
        with caplog.at_level("WARNING"):
            assert run(self._api(timeout).set_property("did", 1, 4, 1)) is True
        assert "1.4=1" in caplog.text and "80001" in caplog.text

    def test_set_property_accepts_miot_in_progress_row_code(self):
        """MIoT row code 1 = accepted, still being applied by the device."""
        body = {"code": 0, "data": {"result": [{"siid": 1, "piid": 4, "code": 1}]}}
        assert run(self._api(body).set_property("did", 1, 4, 1)) is True

    def test_set_property_logs_the_rejecting_code(self, caplog):
        body = {"code": 0, "data": {"result": [{"siid": 1, "piid": 3, "code": -4004}]}}
        with caplog.at_level("WARNING"):
            assert run(self._api(body).set_property("did", 1, 3, 0)) is False
        assert "1.3=0" in caplog.text and "-4004" in caplog.text

    def test_set_property_top_level_error_wins_over_result_codes(self):
        body = {"code": -1, "data": {"result": [{"siid": 23, "piid": 1, "code": 0}]}}
        assert run(self._api(body).set_property("did", 23, 1, 1)) is False

    def test_set_property_string_zero_code_is_accepted(self):
        assert run(self._api({"code": "0", "data": None}).set_property("did", 23, 1, 1)) is True

    def test_get_properties_null_data_returns_empty(self):
        assert run(self._api({"data": None}).get_properties("did", [{"siid": 2, "piid": 1}])) == []

    def test_h15_write_rejects_top_level_error_even_when_data_is_dict(self):
        body = {"code": -1, "data": {"code": 0, "result": [{"siid": 16, "piid": 1, "code": 0}]}}
        assert run(self._api(body).set_h15_properties("did", {(16, 1): 1})) is False

    def test_device_id_is_normalized_to_string_in_rpc_payloads(self):
        seen = []

        def handler(url, kwargs):
            if "oauth/token" in url:
                return FakeResponse(200, TOKEN_OK)
            seen.append(kwargs["json"])
            return FakeResponse(200, {"code": 0, "data": []})

        api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
        run(api.get_status_props(-12345678, ["2.1"]))
        assert seen[-1]["did"] == "-12345678"


def test_concurrent_401_triggers_only_one_relogin():
    state = {"logins": 0, "token": "token-1"}

    class AsyncLoginResponse(FakeResponse):
        async def json(self, content_type=None):
            await asyncio.sleep(0)
            return self._body

    def handler(url, kwargs):
        if "oauth/token" in url:
            state["logins"] += 1
            state["token"] = f"token-{state['logins']}"
            return AsyncLoginResponse(200, {"access_token": state["token"], "uid": "UID1"})
        if kwargs["headers"]["dreame-auth"] == "bearer token-1":
            return FakeResponse(401, {})
        return FakeResponse(200, {"data": [{"key": "2.1", "value": "7"}]})

    async def run_concurrent():
        api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
        await api.login()
        assert state["logins"] == 1
        results = await asyncio.gather(
            api.get_status_props("did", ["2.1"]),
            api.get_status_props("did", ["2.1"]),
            api.get_status_props("did", ["2.1"]),
        )
        assert results == [{"2.1": 7}] * 3
        assert state["logins"] == 2  # initial + single serialized re-login

    asyncio.run(run_concurrent())


def test_auto_discovery_sends_matching_rlc_for_probed_region():
    seen_rlc = {}

    def handler(url, kwargs):
        if "oauth/token" in url:
            return FakeResponse(200, TOKEN_OK)
        host = urlsplit(url).hostname
        region = host.split(".", 1)[0]
        seen_rlc[region] = kwargs["headers"]["dreame-rlc"]
        rows = [{"did": "d1"}] if region == "us" else []
        return FakeResponse(200, {"data": {"page": {"records": rows}}})

    api = DreameAPI("u", "p", region="auto", country="IL", session=FakeSession(handler))
    assert run(api.get_devices()) == [{"did": "d1"}]
    assert seen_rlc["sg"] == _compute_rlc("sg", "IL")
    assert seen_rlc["us"] == _compute_rlc("us", "IL")


# Servers without an address on 2027-01-02: every request to them fails.
MISSING_SERVERS = ("de", "tw", "in", "i2")


@pytest.mark.parametrize("country", ["TW", "IN"])
@pytest.mark.parametrize(
    "hint",
    [{}]
    + [{"region": region} for region in MISSING_SERVERS]
    + [{"domain": f"https://{region}.iot.dreame.tech"} for region in MISSING_SERVERS],
)
def test_automatic_server_never_uses_one_that_does_not_exist(country, hint):
    """A Taiwanese or Indian account could not be added: no server to sign in to."""
    hosts = []

    def handler(url, kwargs):
        hosts.append(urlsplit(url).hostname)
        if "oauth/token" in url:
            return FakeResponse(200, {**TOKEN_OK, **hint})
        return FakeResponse(200, {"data": {"page": {"records": []}}})

    api = DreameAPI("u", "p", region="auto", country=country, session=FakeSession(handler))
    assert run(api.get_devices()) == []
    assert hosts[:2] == ["sg.iot.dreame.tech"] * 2
    assert set(hosts) == {f"{name}.iot.dreame.tech" for name in ("eu", "sg", "us", "kr", "ru", "cn")}


@pytest.mark.parametrize("region", MISSING_SERVERS)
def test_device_saved_with_a_missing_server_still_loads(region):
    """It can then be changed in Home Assistant; a new device cannot choose it."""
    assert DreameAPI("u", "p", region=region, country="TW").region == region
    assert region not in REGIONS


def test_every_server_offered_is_known():
    assert set(REGIONS) == {"auto", *AUTO_REGION_ORDER}


@pytest.mark.parametrize(
    "bad_domain",
    [
        "https://evil.com?.dreame.tech",
        "https://evil.com#.dreame.tech",
        "https://user:pass@eu.iot.dreame.tech",
        ".dreame.tech",
        "dreame.tech",
        "https://eu.iot.dreame.tech?x=1",
        "https://eu.iot.dreame.tech#frag",
        "https://notdreame.tech",
        "ftp://eu.iot.dreame.tech",
    ],
)
def test_set_domain_rejects_unsafe_urls(bad_domain):
    api = DreameAPI("u", "p", country="DE", session=FakeSession(lambda u, k: FakeResponse(200, TOKEN_OK)))
    before_url, before_region = api._base_url, api.region
    api._set_domain(bad_domain)
    assert api._base_url == before_url
    assert api.region == before_region


@pytest.mark.parametrize(
    ("raw_domain", "expected_host", "expected_region"),
    [
        ("i2.iot.dreame.tech", "i2.iot.dreame.tech", "i2"),
        ("https://sg.iot.dreame.tech:9999/ignored", "sg.iot.dreame.tech", "sg"),
    ],
)
def test_set_domain_accepts_valid_dreame_host_and_forces_port(raw_domain, expected_host, expected_region):
    api = DreameAPI("u", "p", country="DE", session=FakeSession(lambda u, k: FakeResponse(200, TOKEN_OK)))
    api._set_domain(raw_domain)
    assert_secure_origin(api._base_url, expected_host)
    assert api.region == expected_region


@pytest.mark.parametrize("body", [None, [], "ok", 123])
def test_non_dict_json_response_raises_api_error(body):
    login_api = DreameAPI("u", "p", country="DE", session=FakeSession(lambda u, k: FakeResponse(200, body)))
    with pytest.raises(DreameAPIError):
        run(login_api.login())

    post_api = DreameAPI(
        "u",
        "p",
        country="DE",
        session=FakeSession(lambda u, k: FakeResponse(200, TOKEN_OK if "oauth/token" in u else body)),
    )
    with pytest.raises(DreameAPIError):
        run(post_api.get_status_props("did", ["2.1"]))


def test_h15_extras_endpoints_accept_string_zero_code():
    def handler(url, kwargs):
        if "oauth/token" in url:
            return FakeResponse(200, TOKEN_OK)
        if "statitics-data" in url:
            return FakeResponse(200, {"code": "0", "data": [{"day": "2026-12-03", "data": "60"}]})
        if "event-data" in url:
            return FakeResponse(200, {"code": "0", "data": [{"eventTime": 1700000000000, "valueStr": "[]"}]})
        if "checkDeviceVersionV2" in url:
            return FakeResponse(200, {"code": "0", "data": {"curVersion": "2.1.8"}})
        raise AssertionError(f"Unexpected URL: {url}")

    api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
    assert run(api.get_clean_statistics("did", 64, 1, 0, 1, "UTC")) == [{"day": "2026-12-03", "data": "60"}]
    assert run(api.get_clean_sessions("did", 0, 1)) == [{"eventTime": 1700000000000, "valueStr": "[]"}]
    assert run(api.check_device_version("did")) == {"curVersion": "2.1.8"}


def test_read_properties_batches_by_ten_and_retries_timeouts(monkeypatch):
    """Verified on an H14 Pro: 50-property batches time out (80001), 10 answer."""
    import custom_components.dreame_wet_dry_vacuum.api as api_module

    async def no_sleep(_):
        return None

    monkeypatch.setattr(api_module.asyncio, "sleep", no_sleep)
    batches = []

    def handler(url, kw):
        if "oauth/token" in url:
            return FakeResponse(200, TOKEN_OK)
        rows = kw["json"]["data"]["params"]
        batches.append(len(rows))
        if len(batches) == 1:
            return FakeResponse(200, {"code": 80001, "msg": "timeout"})
        return FakeResponse(200, {"code": 0, "data": {"result": [
            {"siid": r["siid"], "piid": r["piid"], "code": 0 if r["piid"] != 9 else -704002,
             "value": None if r["piid"] == 12 else "1"}
            for r in rows
        ]}})

    api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
    keys = [(1, p) for p in range(1, 16)]
    values = run(api.read_properties("did", keys))
    assert batches == [10, 10, 5]  # first batch retried once, then the remaining 5
    assert values[(1, 3)] == 1  # "1" parsed to int
    assert (1, 9) not in values  # property error code
    assert (1, 12) not in values  # no value
    assert len(values) == 13


@pytest.mark.parametrize(
    ("region", "hostname"),
    [
        ("auto", "sg.iot.dreame.tech"),
        ("sg", "sg.iot.dreame.tech"),
        ("eu", "eu.iot.dreame.tech"),
    ],
)
def test_australian_login_preserves_country_on_selected_backend(region, hostname):
    def handler(url, kw):
        assert_secure_origin(url, hostname)
        assert kw["data"]["country"] == "AU"
        backend = "sg" if region == "auto" else region
        assert kw["headers"]["dreame-rlc"] == _compute_rlc(backend, "AU")
        return FakeResponse(200, TOKEN_OK)

    session = FakeSession(handler)
    api = DreameAPI("user", "pw", region=region, country="au", session=session)
    run(api.login())
    assert api.country == "AU"
    assert api.access_token == "token-1"
    assert len(session.calls) == 1


def test_australian_auto_login_rejection_does_not_try_other_servers():
    session = FakeSession(
        lambda url, kw: FakeResponse(401, {"error": "unauthorized"})
    )
    api = DreameAPI("user", "pw", region="auto", country="AU", session=session)
    with pytest.raises(DreameAuthError):
        run(api.get_devices())
    assert len(session.calls) == 1
    assert_secure_origin(session.calls[0], "sg.iot.dreame.tech")


def test_australian_auto_discovery_follows_login_region_hint():
    def handler(url, kw):
        if "oauth/token" in url:
            assert_secure_origin(url, "sg.iot.dreame.tech")
            return FakeResponse(200, {**TOKEN_OK, "region": "eu"})
        assert_secure_origin(url, "eu.iot.dreame.tech")
        assert kw["headers"]["dreame-rlc"] == _compute_rlc("eu", "AU")
        return FakeResponse(200, {"data": {"page": {"records": [{"did": "1"}]}}})

    api = DreameAPI("user", "pw", region="auto", country="AU", session=FakeSession(handler))
    assert run(api.get_devices()) == [{"did": "1"}]
    assert api.region == "eu"


def test_bind_domain_sets_command_prefix_and_routes_all_rpcs():
    command_urls = []

    def handler(url, kw):
        if "oauth/token" in url:
            return FakeResponse(200, TOKEN_OK)
        command_urls.append(url)
        method = kw["json"]["data"]["method"]
        if method == "action":
            return FakeResponse(200, {"code": 0, "data": {"code": 0}})
        return FakeResponse(
            200,
            {
                "code": 0,
                "data": {
                    "code": 0,
                    "result": [{"siid": 1, "piid": 3, "code": 0, "value": 1}],
                },
            },
        )

    api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
    assert api.iot_prefix == "10000"
    api.set_bind_domain("20001.mt.eu.iot.dreame.tech:19974")
    assert api.iot_prefix == "20001"
    # Invalid or non-numeric labels must not overwrite a valid prefix.
    for bad in (None, "", "eu.iot.dreame.tech:13267", "mqtt.example", "../evil", "20002/x"):
        api.set_bind_domain(bad)
        assert api.iot_prefix == "20001"

    assert run(api.get_properties("did", [{"siid": 1, "piid": 3}]))
    assert run(api.set_property("did", 1, 3, 1))
    assert run(api.set_h15_properties("did", {(1, 3): 1}))
    assert len(command_urls) == 3
    assert all("/dreame-iot-com-20001/device/sendCommand" in u for u in command_urls)


def test_get_device_record_updates_bind_domain_prefix():
    record = {
        "did": "saved",
        "model": "dreame.hold.w2306e",
        "bindDomain": "20001.mt.eu.iot.dreame.tech:19974",
    }

    def handler(url, kw):
        if "oauth/token" in url:
            return FakeResponse(200, TOKEN_OK)
        if url.endswith("/device/info"):
            return FakeResponse(200, {"code": 0, "success": True, "data": record})
        return FakeResponse(200, {"data": {"page": {"records": []}}})

    api = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
    assert api.iot_prefix == "10000"
    assert run(api.get_device_record("saved", [record])) == record
    assert api.iot_prefix == "20001"

    api_direct = DreameAPI("u", "p", country="DE", session=FakeSession(handler))
    assert run(api_direct.get_device_record("saved", [])) == record
    assert api_direct.iot_prefix == "20001"


@pytest.mark.parametrize(
    ("body", "ok", "answer"),
    [
        (
            {"code": 0, "data": {"code": 0, "did": "secret-did", "result": [
                {"did": "secret-did", "siid": 1, "piid": 3, "code": 0, "value": "secret"},
            ]}},
            True,
            {"code": 0, "data_code": 0, "rows": [
                {"siid": 1, "piid": 3, "code": 0, "unsupported": False},
            ]},
        ),
        (
            {"code": 0, "data": {"code": 0, "result": [{"siid": 1, "piid": 3, "code": 0, "value": -1}]}},
            False,
            {"code": 0, "data_code": 0, "rows": [
                {"siid": 1, "piid": 3, "code": 0, "unsupported": True},
            ]},
        ),
        (
            {"code": 80001, "msg": "secret-did timed out", "data": None},
            True,
            {"code": 80001, "data": "NoneType"},
        ),
        (
            {"code": "secret", "data": {"result": ["secret"]}},
            False,
            {"code": "invalid", "data_code": None, "rows": ["invalid"]},
        ),
    ],
)
def test_h15_write_keeps_only_the_result_codes(body, ok, answer):
    session = FakeSession(lambda url, kw: FakeResponse(
        200, TOKEN_OK if "oauth/token" in url else body
    ))
    api = DreameAPI("u", "p", country="IL", session=session)
    assert api.last_set_answer is None
    assert run(api.set_h15_properties("secret-did", {(1, 3): 1})) is ok
    assert api.last_set_answer == answer
    assert "secret" not in str(api.last_set_answer)


@pytest.mark.parametrize(
    "domain",
    ["https://eu.iot.dreame.tech/?token=secret", "https://user:secret@eu.iot.dreame.tech", "secret.example"],
)
def test_refused_login_domain_is_not_logged(domain, caplog):
    api = DreameAPI("u", "p", region="auto", country="DE", session=object())
    base_url = api._base_url
    with caplog.at_level("DEBUG"):
        api._set_domain(domain)
    assert api._base_url == base_url
    assert "Ignoring unexpected Dreame login domain" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize(("value", "unsupported"), [("secret", False), (-1, True), ("-1", True)])
def test_refused_row_logs_codes_only(value, unsupported, caplog):
    api = DreameAPI("u", "p", region="eu", country="DE", session=object())

    async def reply(_url, _payload):
        row = {"siid": 16, "piid": "secret", "code": -4004, "value": value}
        return {"code": 0, "data": {"code": 0, "result": [row]}}

    api._authed_post = reply
    with caplog.at_level("DEBUG"):
        assert run(api.set_h15_properties("did", {(16, 1): 1})) is False
    assert f"siid=16, piid=invalid, code=-4004, unsupported={unsupported}" in caplog.text
    assert "secret" not in caplog.text


# --- settings the app shows for a model (diagnostics) ---

APP_URL = "https://oss.iot.dreame.tech/pd/app/abc.zip"


def _archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


class FileResponse(FakeResponse):
    def __init__(self, status, data=b""):
        super().__init__(status, {})
        self.content = self
        self._data = data

    async def iter_chunked(self, size):
        for start in range(0, len(self._data), size):
            yield self._data[start : start + size]


class AppSession(FakeSession):
    """Signs in, then answers the app's record and its archive."""

    def __init__(self, record, data=b"", status=200):
        super().__init__(lambda url, kwargs: FakeResponse(200, TOKEN_OK))
        self.gets = []
        self._record, self._data, self._status = record, data, status

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        if "appplugin" in url:
            return FakeResponse(200, {"code": 0, "data": self._record})
        return FileResponse(self._status, self._data)


def _app_settings(record, data=b"", status=200):
    session = AppSession(record, data, status)
    api = DreameAPI("u", "p", region="cn", country="CN", session=session)
    return session, run(api.get_app_settings("dreame.hold.w2449p"))


RECORD = {
    "url": "https://oss.iot.dreame.tech/x/abcdreame.vacuum.common_1240.zip",
    "resPackageUrl": APP_URL, "resPackageVersion": 9,
}


def test_app_settings_come_from_the_archive_of_the_model():
    data = _archive({"config.json": '{"mechanicalArm": true}', "other.txt": "not read"})
    session, found = _app_settings(RECORD, data)
    assert found == {"app_code": "1240", "version": 9, "settings": {"mechanicalArm": True}}
    (record_url, record_call), (file_url, file_call) = session.gets
    assert_secure_origin(record_url, "cn.iot.dreame.tech")
    assert record_call["params"]["model"] == "dreame.hold.w2449p"
    # The file server gets no credential, and the app's code is not downloaded.
    assert file_url == APP_URL
    assert "headers" not in file_call and file_call["allow_redirects"] is False


@pytest.mark.parametrize("record", [None, {}, {"version": -1, "url": "", "resPackageUrl": ""}])
def test_app_settings_of_a_model_unknown_to_the_server(record):
    session, found = _app_settings(record)
    assert found is None
    # Asked for both app versions, and nothing downloaded.
    assert [call["params"]["appVer"] for _, call in session.gets] == [150, 148]


@pytest.mark.parametrize("url", [
    "http://oss.iot.dreame.tech/a.zip",
    "https://oss.iot.dreame.tech.example.com/a.zip",
    "https://192.168.1.10/a.zip",
    "https://oss.iot.dreame.tech:8443/a.zip",
    "https://[broken/a.zip",
    ["https://oss.iot.dreame.tech/a.zip"],
])
def test_app_archive_from_an_unexpected_address_is_not_downloaded(url):
    session = AppSession({**RECORD, "resPackageUrl": url})
    api = DreameAPI("u", "p", region="cn", country="CN", session=session)
    with pytest.raises(DreameAPIError, match="Unexpected address"):
        run(api.get_app_settings("dreame.hold.w2449p"))
    assert len(session.gets) == 1


@pytest.mark.parametrize(("data", "status"), [
    (b"", 404),
    (b"not a zip", 200),
    (_archive({"other.json": "{}"}), 200),
    (_archive({"config.json": "[1]"}), 200),
    (_archive({"config.json": "{broken"}), 200),
    (_archive({"config.json": " " * 70_000}), 200),
])
def test_unusable_app_archive_raises_an_api_error(data, status):
    with pytest.raises(DreameAPIError):
        _app_settings(RECORD, data, status)


def test_app_archive_size_is_limited(monkeypatch):
    monkeypatch.setattr(api_module, "_APP_FILE_MAX_SIZE", 10)
    with pytest.raises(DreameAPIError, match="too large"):
        _app_settings(RECORD, _archive({"config.json": "{}"}))
