"""A Dreame cloud and its vacuums, answering the requests of the integration.

It replaces the HTTP session, so that the login, the retries and the error
handling of api.py run as they do with the real cloud.
"""
from __future__ import annotations

from typing import Any, Self
from urllib.parse import SplitResult, urlsplit

USERNAME = "someone@example.invalid"
PASSWORD = "correct-password"
UID = "AB987654"
DID = "-123456789"
SERIAL = "SERIAL0123456"

H14 = {
    "1.4": 1, "1.5": SERIAL, "1.7": 1, "1.8": 4, "1.9": 1, "1.10": 1, "1.12": 600,
    "1.13": 1111111, "1.14": 30, "1.17": 2, "1.47": 1782000000, "1.54": 12, "1.64": 600,
    "2.1": 4, "3.1": 97, "4.1": 0, "4.2": 0, "6.6": 30000, "6.7": 29000, "7.6": 20000,
    "16.3": 0, "19.2": 15000, "19.3": 14000,
}
MIX = {
    "1.5": SERIAL, "1.6": 0, "1.7": 0, "1.8": 3, "1.28": 4, "1.29": 0, "1.30": 0,
    "1.47": 1782000000, "1.54": 16, "1.64": 0, "1.84": 0, "2.1": 4, "3.1": 86, "4.1": 0,
    "4.2": 0, "6.6": 3600, "6.7": 3329, "17.9": 1200, "17.10": 1147, "19.2": 3600,
    "19.3": 3346,
}
PRO_HEAT = {
    "1.3": 1, "1.4": 0, "1.5": SERIAL, "1.6": 0, "1.7": 1, "1.8": 6, "1.9": 1, "1.10": 3,
    "1.11": 0, "1.12": 600, "1.13": 1111111, "1.14": 60, "1.17": 3, "1.28": 4, "1.29": 0,
    "1.30": 0, "1.47": 1782000000, "1.54": 3, "1.56": 0, "1.57": 0, "1.64": 90, "1.65": 0,
    "1.66": 0, "1.67": 5, "1.75": 6, "1.81": 6, "1.82": 3, "1.83": 3, "2.1": 4, "3.1": 97,
    "4.1": 0, "4.2": 0, "4.3": 0, "4.6": 0, "6.6": 3600, "6.7": 3575, "10.1": 1, "16.1": 1,
    "16.2": 3, "16.3": 1, "16.4": 2, "16.6": 0, "16.7": 3, "16.8": 2, "19.2": 3600,
    "19.3": 3581, "23.1": 1, "24.1": 0, "26.1": 1,
}

# One vacuum for each profile, plus the model with its own variant of one.
VACUUMS: dict[str, dict[str, Any]] = {
    "dreame.hold.w2306e": H14,
    "dreame.hold.w2318e": {**H14, "7.7": 19000},
    "dreame.hold.w2449e": PRO_HEAT,
    "dreame.hold.w2449n": PRO_HEAT,
    "dreame.hold.w2448e": PRO_HEAT,
    "dreame.hold.w2506": MIX,
    "dreame.hold.w2515e": MIX,
    "dreame.hold.w2625l": PRO_HEAT,
    "dreame.hold.w2619e": PRO_HEAT,
    "dreame.hold.unknown": H14,
}


class FakeResponse:
    def __init__(self, status: int, body: Any) -> None:
        self.status = status
        self._body = body

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def json(self, content_type: str | None = None) -> Any:
        return self._body

    async def text(self) -> str:
        return str(self._body)


class FakeCloud:
    """An account with one or more vacuums; the tests change its attributes."""

    # Read by the client, as on a real session.
    closed = False

    def __init__(self, model: str) -> None:
        self.devices = [self.device(DID, model)]
        self.props = dict(VACUUMS.get(model, {}))
        # Dates the cloud saved the values, in milliseconds (June 2026 if absent).
        self.dates: dict[str, int] = {}
        # False: the vacuum does not answer the cloud.
        self.vacuum_answers = True
        self.password_accepted = True
        self.down = False
        self.logins = 0
        # The last login: server, account and country.
        self.signed_in: tuple[str, str, str] | None = None
        self.token = ""
        # Properties of each write received, in order.
        self.writes: list[dict[str, Any]] = []

    @staticmethod
    def device(did: str, model: str) -> dict[str, Any]:
        return {
            "did": did, "model": model, "online": True, "battery": 97, "latestStatus": 4,
            "ver": "1.0", "bindDomain": "10000.mt.eu.iot.dreame.tech:19973",
            "deviceInfo": {"displayName": f"Vacuum {did}"},
        }

    def expire_token(self) -> None:
        """The cloud refuses the current token until the next login."""
        self.token = "expired"

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._answer(urlsplit(url), kwargs)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._answer(urlsplit(url), kwargs)

    def _answer(self, url: SplitResult, request: dict[str, Any]) -> FakeResponse:
        path = url.path
        if self.down:
            return FakeResponse(503, "unavailable")
        if path.endswith("/oauth/token"):
            if not self.password_accepted:
                return FakeResponse(401, {"error": "invalid_grant"})
            self.logins += 1
            self.token = f"secret-token-{self.logins}"
            data = request["data"]
            self.signed_in = (url.hostname or "", data["username"], data["country"])
            return FakeResponse(200, {"access_token": self.token, "uid": UID, "region": "eu"})
        if not any(self.token in str(value) for value in request["headers"].values()):
            return FakeResponse(401, {"code": 401})
        payload = request.get("json") or {}
        if path.endswith("/device/listV2"):
            return self._ok({"page": {"records": self.devices}})
        if path.endswith("/iotstatus/props"):
            keys = payload["keys"].split(",")
            return self._ok(
                [
                    {
                        "key": key,
                        "value": self.props[key],
                        "updateDate": self.dates.get(key, 1782000000000),
                    }
                    for key in keys
                    if key in self.props
                ]
            )
        if path.endswith("/device/sendCommand"):
            return self._command(payload["data"])
        # History, firmware, app settings: nothing to report.
        return self._ok(None)

    def _command(self, command: dict[str, Any]) -> FakeResponse:
        names = {f"{row['siid']}.{row['piid']}": row for row in command["params"]}
        if command["method"] == "set_properties":
            self.writes.append({name: row["value"] for name, row in names.items()})
            self.props.update(self.writes[-1])
        if not self.vacuum_answers:
            return FakeResponse(200, {"code": 80001, "success": False, "data": None})
        return self._ok(
            {
                "code": 0,
                "result": [
                    {"siid": row["siid"], "piid": row["piid"], "code": 0, "value": self.props[name]}
                    if name in self.props
                    else {"siid": row["siid"], "piid": row["piid"], "code": -1}
                    for name, row in names.items()
                ],
            }
        )

    @staticmethod
    def _ok(data: Any) -> FakeResponse:
        return FakeResponse(200, {"code": 0, "success": True, "data": data})
