"""Dreame Home cloud API client."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import random
import re
import string
import time
import zipfile
import zlib
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from Crypto.Cipher import AES

from .const import (
    CN_BASE_URL,
    DREAME_BASIC_AUTH,
    DREAME_IOT_PREFIX,
    DREAME_PASSWORD_SALT,
    DREAME_RLC_KEY,
    DREAME_TENANT_ID,
    ENDPOINTS,
    EU_BASE_URL,
)

_LOGGER = logging.getLogger(__name__)

# de, tw, in and i2 have no address (checked on 2027-01-02). They stay here only
# so that a device added with one of them still loads and can be reconfigured.
REGION_URLS = {
    "eu": EU_BASE_URL,
    "de": "https://de.iot.dreame.tech:13267",
    "cn": CN_BASE_URL,
    "us": "https://us.iot.dreame.tech:13267",
    "ru": "https://ru.iot.dreame.tech:13267",
    "tw": "https://tw.iot.dreame.tech:13267",
    "sg": "https://sg.iot.dreame.tech:13267",
    "in": "https://in.iot.dreame.tech:13267",
    "i2": "https://i2.iot.dreame.tech:13267",
    "kr": "https://kr.iot.dreame.tech:13267",
}

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

# Safe bootstrap choices for automatic discovery. The account country is an ISO
# country code and is deliberately separate from the Dreame cloud backend.
COUNTRY_BOOTSTRAP_REGION = {
    # Australian accounts are typically hosted on the Singapore backend;
    # keep country=AU in the login payload and follow any Dreame region hint.
    "AU": "sg",
    "CN": "cn",
    "US": "us",
    "RU": "ru",
    # Taiwan and India have no server of their own.
    "TW": "sg",
    "SG": "sg",
    "IN": "sg",
    "KR": "kr",
}

# MIoT property-set result codes: 0 = done, 1 = accepted and still being
# applied by the device (asynchronous). Negative codes are real errors.
_SET_OK_ROW_CODES = (0, 1)
# Top-level cloud codes meaning "sent, but the device did not answer in time".
# 80001 is returned while the device is busy, yet it still applies the command
# (seen on an H14 Pro while cleaning and on an H15 Pro Heat).
_UNCONFIRMED_TOP_CODES = frozenset({80001})

# The servers that exist.
AUTO_REGION_ORDER = ("eu", "sg", "us", "kr", "ru", "cn")
_MISSING_REGIONS = frozenset(REGION_URLS) - frozenset(AUTO_REGION_ORDER)
AUTO_DISCOVERY_TIMEOUT = aiohttp.ClientTimeout(total=10)

# App versions to ask the settings of a model for, newest first.
_APP_VERSIONS = (150, 148)
# The archive with these settings (2 to 7 MB) is only accepted from Dreame's
# file server or the Alibaba storage behind it, and sent no credentials.
_APP_FILE_HOSTS = (".dreame.tech", ".aliyuncs.com")
_APP_FILE_TIMEOUT = aiohttp.ClientTimeout(total=90)
_APP_FILE_MAX_SIZE = 30 * 1024 * 1024
_APP_SETTINGS_MAX_SIZE = 64 * 1024
_APP_CODE_RE = re.compile(r"_(\d{1,6})\.zip$")



def _md5_password(password: str) -> str:
    return hashlib.md5((password + DREAME_PASSWORD_SALT).encode()).hexdigest()


def parse_cache_date(value: Any) -> datetime | None:
    """Return the date the cloud saved a value, sent in milliseconds."""
    try:
        return datetime.fromtimestamp(int(value) / 1000, UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _parse_prop_value(value: Any) -> Any:
    """Parse an iotstatus value (returned as a string) to a native type.

    "0" -> 0, "[81]" -> [81], "abc" -> "abc". Keeps types consistent with the
    MQTT feed, which delivers ints/lists natively.
    """
    if not isinstance(value, str):
        return value
    s = value.strip()
    if s and (s[0] in "[-" or s.isdigit()):
        try:
            return json.loads(s)
        except (ValueError, TypeError):
            pass
    return value


def _compute_rlc(region: str = "eu", country: str = "DE") -> str:
    """Generate the dreame-rlc header value via AES-128-ECB."""
    plain = f"{region}|en|{country.upper()}"
    key = DREAME_RLC_KEY
    cipher = AES.new(key, AES.MODE_ECB)
    # Pad to 16-byte block
    pad_len = 16 - (len(plain) % 16)
    plain_padded = plain + chr(pad_len) * pad_len
    encrypted = cipher.encrypt(plain_padded.encode("utf-8"))
    return encrypted.hex()


def _random_request_id() -> str:
    return "".join(random.choices(string.digits, k=8))


def _describe_reply(status: int, body: Any) -> str:
    """Describe a failed reply by its codes only.

    Error messages end up in the Home Assistant log, which users attach to
    public issues, and the reply can hold account or device identifiers.
    """
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    code = _parse_prop_value(body.get("code")) if isinstance(body, dict) else None
    if isinstance(code, int) and not isinstance(code, bool):
        return f"{status}, cloud code {code}"
    return str(status)


def _read_app_settings(data: bytes) -> dict[str, Any] | None:
    """Return the settings file of an app archive, and nothing else from it."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("config.json")
            if info.file_size > _APP_SETTINGS_MAX_SIZE:
                return None
            settings = json.loads(archive.read(info).decode("utf-8-sig"))
    except (KeyError, ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error):
        return None
    return settings if isinstance(settings, dict) else None


class DreameAPIError(Exception):
    pass


class DreameAuthError(DreameAPIError):
    pass


class DreameAPI:
    """Client for the Dreame Home cloud API."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "eu",
        country: str = "",
        session: aiohttp.ClientSession | None = None,
        request_timeout: aiohttp.ClientTimeout | None = None,
    ) -> None:
        self._username = username
        self._password = password
        self._requested_region = region
        self._country = country.upper()
        if len(self._country) != 2:
            raise ValueError("Dreame account country must be a two-letter ISO country code")
        if region == "auto":
            self._region = COUNTRY_BOOTSTRAP_REGION.get(self._country, "eu")
        elif region in REGION_URLS:
            self._region = region
        else:
            raise ValueError(f"Unsupported Dreame cloud region: {region}")
        self._base_url = REGION_URLS[self._region]
        self._access_token: str | None = None
        self._uid: str | None = None
        self._session = session
        self._owns_session = session is None
        self._request_timeout = request_timeout or (
            AUTO_DISCOVERY_TIMEOUT if region == "auto" else REQUEST_TIMEOUT
        )
        self._rlc = _compute_rlc(self._region, self._country)
        self._region_discovery_done = region != "auto"
        self._login_lock = asyncio.Lock()
        # Overridden from the device bindDomain once known (see set_bind_domain).
        self._iot_prefix: str = DREAME_IOT_PREFIX
        # Result codes of the last set_h15_properties answer (diagnostics).
        self.last_set_answer: dict[str, Any] | None = None

    @property
    def iot_prefix(self) -> str:
        """Shard prefix used in /dreame-iot-com-{prefix}/device/sendCommand."""
        return self._iot_prefix

    def set_bind_domain(self, bind_domain: str | None) -> None:
        """Route device commands to the shard the device is bound to.

        The command endpoint is /dreame-iot-com-{prefix}/device/sendCommand where
        {prefix} is the numeric first label of the device's bindDomain (e.g.
        "20001.mt.eu.iot.dreame.tech:19974" -> "20001"), as done by the app and
        Tasshack/dreame-vacuum. Ignore missing or non-numeric labels so we never
        build a broken command path.
        """
        if not isinstance(bind_domain, str):
            return
        prefix = bind_domain.strip().split(":", 1)[0].split(".", 1)[0]
        if prefix.isascii() and prefix.isdigit():
            self._iot_prefix = prefix

    def _send_command_url(self) -> str:
        return self._base_url + ENDPOINTS["send_command"].format(
            prefix=self._iot_prefix
        )

    @property
    def region(self) -> str:
        """Selected cloud backend after discovery."""
        return self._region

    @property
    def country(self) -> str:
        """Country code used for the account login."""
        return self._country

    def _set_region(self, region: str) -> None:
        """Switch to a known Dreame cloud backend without re-authenticating."""
        if region not in REGION_URLS:
            return
        self._region = region
        self._base_url = REGION_URLS[region]
        self._rlc = _compute_rlc(region, self._country)

    def _set_domain(self, domain: str) -> None:
        """Use a Dreame-provided API domain when it is safe to trust."""
        raw = domain.strip()
        # The domain itself is never logged: it comes from the login answer.
        if not raw or "?" in raw or "#" in raw:
            _LOGGER.warning("Ignoring unexpected Dreame login domain (empty or with parameters)")
            return
        candidate = raw if "://" in raw else f"https://{raw}"
        parts = urlsplit(candidate)
        host = (parts.hostname or "").lower()
        if (
            parts.scheme not in ("https", "http")
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or not host.endswith(".dreame.tech")
            or len(host) <= len(".dreame.tech")
            or host.startswith(".")
            or ".." in host
        ):
            _LOGGER.warning("Ignoring unexpected Dreame login domain (not a dreame.tech host)")
            return
        self._base_url = f"https://{host}:13267"
        prefix = host.split(".", 1)[0]
        if prefix in REGION_URLS:
            self._region = prefix
            self._rlc = _compute_rlc(prefix, self._country)

    @property
    def uid(self) -> str | None:
        """Account uid, available after login()."""
        return self._uid

    @property
    def access_token(self) -> str | None:
        """Current access token, available after login()."""
        return self._access_token

    def _get_base_headers(self, rlc: str | None = None) -> dict[str, str]:
        return {
            "user-agent": "Dart/3.2 (dart:io)",
            "dreame-meta": "cv=i_829",
            "dreame-rlc": rlc or self._rlc,
            "tenant-id": DREAME_TENANT_ID,
        }

    def _get_auth_headers(self, region: str | None = None) -> dict[str, str]:
        rlc = _compute_rlc(region, self._country) if region else self._rlc
        headers = self._get_base_headers(rlc)
        headers["dreame-auth"] = f"bearer {self._access_token}"
        headers["content-type"] = "application/json"
        return headers

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        # Only close a session we created ourselves, never a shared one.
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()

    async def login(self) -> None:
        """Authenticate and store access token."""
        session = await self._get_session()
        url = self._base_url + ENDPOINTS["token"]

        headers = self._get_base_headers()
        headers["authorization"] = DREAME_BASIC_AUTH
        headers["content-type"] = "application/x-www-form-urlencoded"

        data = {
            "grant_type": "password",
            "scope": "all",
            "platform": "IOS",
            "type": "account",
            "username": self._username,
            "password": _md5_password(self._password),
            "country": self._country,
            "lang": "en",
        }

        try:
            async with session.post(
                url, headers=headers, data=data, timeout=self._request_timeout
            ) as resp:
                if resp.status != 200:
                    reply = _describe_reply(resp.status, await resp.text())
                    # Only an explicit rejection means bad credentials. A cloud
                    # outage (5xx), rate limit (429) or anything else is
                    # temporary and must not trigger re-authentication.
                    if resp.status in (400, 401, 403):
                        raise DreameAuthError(f"Login failed ({reply})")
                    raise DreameAPIError(f"Login temporarily failed ({reply})")
                result = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise DreameAPIError(f"Login request failed: {err}") from err

        if not isinstance(result, dict):
            raise DreameAPIError(f"Unexpected login response type: {type(result).__name__}")

        if "access_token" not in result:
            raise DreameAuthError(f"No access_token in login response ({_describe_reply(200, result)})")

        self._access_token = result["access_token"]
        self._uid = result.get("uid")

        # Dreame may tell us the account's actual backend in the login response.
        # Try that metadata before the other discovery candidates. A login
        # hint alone does not prove that device discovery has succeeded.
        response_region = str(result.get("region") or "").lower()
        response_domain = str(result.get("domain") or "").strip().lower()
        # Once discovery has settled on a backend, a re-login (token expiry,
        # 401) must keep it: the hint can differ from where the device is.
        if self._requested_region == "auto" and not self._region_discovery_done:
            # A server that does not exist would end the discovery right there.
            domain_region = response_domain.rpartition("://")[2].split(".", 1)[0]
            if response_region in AUTO_REGION_ORDER:
                self._set_region(response_region)
            elif response_domain and domain_region not in _MISSING_REGIONS:
                self._set_domain(response_domain)

        _LOGGER.debug(
            "Dreame login successful, requested_region=%s active_region=%s country=%s",
            self._requested_region,
            self._region,
            self._country,
        )

    async def _authed_post(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST a JSON payload, see _authed_request."""
        return await self._authed_request("post", url, json=payload)

    async def _authed_request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        """Request with bearer auth; re-login and retry exactly once on 401.

        Raises DreameAuthError if the re-login itself is rejected (bad
        credentials), DreameAPIError for transport/protocol failures.
        """
        await self._ensure_logged_in()
        session = await self._get_session()
        for attempt in (1, 2):
            token_used = self._access_token
            try:
                async with getattr(session, method)(
                    url,
                    headers=self._get_auth_headers(),
                    timeout=self._request_timeout,
                    **kwargs,
                ) as resp:
                    if resp.status == 401 and attempt == 1:
                        async with self._login_lock:
                            if self._access_token == token_used:
                                await self.login()
                        continue
                    if resp.status != 200:
                        reply = _describe_reply(resp.status, await resp.text())
                        raise DreameAPIError(f"Request failed ({reply})")
                    body = await resp.json(content_type=None)
                    if not isinstance(body, dict):
                        raise DreameAPIError(
                            f"Unexpected response type: {type(body).__name__}"
                        )
                    return body
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                raise DreameAPIError(f"Request failed: {err}") from err
        raise DreameAPIError("Still unauthorized after re-login")

    async def get_device_info_full(self, device_id: str) -> dict[str, Any]:
        """Return Dreame's full device/info payload for diagnostics."""
        return await self._authed_post(
            self._base_url + "/dreame-user-iot/iotuserbind/device/info",
            {"did": str(device_id)},
        )

    async def get_app_settings(self, model: str) -> dict[str, Any] | None:
        """Return which settings the Dreamehome app shows for a model.

        The app reads them from a small file kept for each model: mostly yes / no
        values (hot water, lifting arm, light, ...). Only this file is read from
        the archive, and the app's code is not downloaded. Returns None when the
        server of this account has nothing for the model.
        """
        for app_version in _APP_VERSIONS:
            reply = await self._authed_request(
                "get",
                self._base_url + "/dreame-product/upgrades/appplugin",
                params={"model": model, "appVer": app_version, "os": 1},
            )
            record = reply.get("data")
            if isinstance(record, dict) and record.get("resPackageUrl"):
                break
        else:
            return None
        settings = await asyncio.to_thread(
            _read_app_settings, await self._download_app_file(record["resPackageUrl"])
        )
        if settings is None:
            raise DreameAPIError("No settings file in the app archive")
        code = _APP_CODE_RE.search(str(record.get("url") or ""))
        return {
            # Models with the same number share the same app code.
            "app_code": code.group(1) if code else None,
            "version": record.get("resPackageVersion"),
            "settings": settings,
        }

    async def _download_app_file(self, url: Any) -> bytes:
        """Download an archive of the app, without any account credential."""
        try:
            parts = urlsplit(url) if isinstance(url, str) else urlsplit("")
            host = (parts.hostname or "").lower()
            trusted = parts.scheme == "https" and parts.port in (None, 443)
        except ValueError:
            host, trusted = "", False
        if not trusted or not host.endswith(_APP_FILE_HOSTS):
            raise DreameAPIError("Unexpected address for the app archive")
        session = await self._get_session()
        data = bytearray()
        try:
            async with session.get(
                url, timeout=_APP_FILE_TIMEOUT, allow_redirects=False
            ) as resp:
                if resp.status != 200:
                    raise DreameAPIError(f"App archive not available ({resp.status})")
                async for chunk in resp.content.iter_chunked(64 * 1024):
                    data += chunk
                    if len(data) > _APP_FILE_MAX_SIZE:
                        raise DreameAPIError("App archive too large")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise DreameAPIError(f"App archive not downloaded ({type(err).__name__})") from err
        return bytes(data)

    async def get_clean_statistics(
        self, device_id: str, piid: int, stat_type: int, begin_ms: int, end_ms: int, time_zone: str
    ) -> list[dict[str, Any]]:
        """App CleanLog chart data: per-period seconds at one dirt level (1.64-1.66)."""
        result = await self._authed_post(
            self._base_url + "/dreame-iot-data/iotaggr/statitics-data",
            {"did": str(device_id), "uid": self.uid, "statisticsType": stat_type,
             "timeZoneId": time_zone, "siid": 1, "piid": piid,
             "beginDate": begin_ms, "endDate": end_ms},
        )
        if not isinstance(result, dict) or _parse_prop_value(result.get("code")) != 0:
            raise DreameAPIError(f"statistics request rejected ({_describe_reply(200, result)})")
        data = result.get("data")
        return data if isinstance(data, list) else []

    async def get_clean_sessions(
        self, device_id: str, begin_ms: int, end_ms: int
    ) -> list[dict[str, Any]]:
        """App CleanLog session list (event siid 30 / eiid 1)."""
        result = await self._authed_post(
            self._base_url + "/dreame-iot-data/iotaggr/event-data",
            {"did": str(device_id), "uid": self.uid, "siid": 30, "eiid": 1,
             "beginDate": begin_ms, "endDate": end_ms},
        )
        if not isinstance(result, dict) or _parse_prop_value(result.get("code")) != 0:
            raise DreameAPIError(f"session request rejected ({_describe_reply(200, result)})")
        data = result.get("data")
        return data if isinstance(data, list) else []

    async def check_device_version(self, device_id: str) -> dict[str, Any]:
        """App OTA page firmware check (read-only)."""
        result = await self._authed_post(
            self._base_url + "/dreame-user-iot/iotuserbind/checkDeviceVersionV2",
            {"did": str(device_id)},
        )
        if not isinstance(result, dict) or _parse_prop_value(result.get("code")) != 0:
            raise DreameAPIError(f"version check rejected ({_describe_reply(200, result)})")
        data = result.get("data")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _extract_device_records(result: dict[str, Any]) -> list[dict[str, Any]]:
        """Extract device records from known Dreame device-list response shapes."""
        data = result.get("data") or {}
        records = (data.get("page") or {}).get("records") or []
        if not records:
            records = data.get("records") or []
        return records

    async def _get_devices_from_url(
        self,
        base_url: str,
        *,
        relogin_on_401: bool,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        payload = {
            "sharedStatus": 1,
            "current": 1,
            "size": 100,
            "lang": "en",
            "timestamp": int(time.time() * 1000),
        }
        url = base_url + ENDPOINTS["device_list"]
        if relogin_on_401:
            result = await self._authed_post(url, payload)
            return self._extract_device_records(result)

        # Auto-discovery reuses the already-issued bearer token. It must not
        # retry the user's password against every backend.
        session = await self._get_session()
        try:
            async with session.post(
                url,
                headers=self._get_auth_headers(region),
                json=payload,
                timeout=self._request_timeout,
            ) as resp:
                if resp.status != 200:
                    return []
                result = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return []
        return self._extract_device_records(result)

    async def get_devices(self) -> list[dict[str, Any]]:
        """Return devices and auto-detect the correct cloud backend when requested.

        The account password is sent once, for the configured account country.
        Automatic discovery then probes the other Dreame backends with that same
        bearer token; it never repeats the password against other servers or
        other countries.
        """
        # Login may redirect the account to its authoritative region/domain.
        # Resolve that before constructing the device-list URL.
        await self._ensure_logged_in()
        records = await self._get_devices_from_url(
            self._base_url, relogin_on_401=True
        )

        if records:
            self._region_discovery_done = True
        if not records and self._requested_region == "auto" and not self._region_discovery_done:
            # A missing/offline device must not restart a full backend search
            # every time the periodic snapshot is refreshed. One bounded scan
            # per client is enough; a reload permits a deliberate fresh attempt.
            self._region_discovery_done = True
            tried = {self._region}
            for region in AUTO_REGION_ORDER:
                if region in tried:
                    continue
                tried.add(region)
                candidate_records = await self._get_devices_from_url(
                    REGION_URLS[region], relogin_on_401=False, region=region
                )
                if candidate_records:
                    self._set_region(region)
                    records = candidate_records
                    _LOGGER.info(
                        "Dreame cloud auto-discovery selected region=%s for country=%s",
                        region,
                        self._country,
                    )
                    break
        self._request_timeout = REQUEST_TIMEOUT

        if records:
            _LOGGER.debug(
                "Dreame device discovery returned %d device(s) for region=%s country=%s; models=%s",
                len(records),
                self._region,
                self._country,
                [record.get("model", "unknown") for record in records],
            )
        else:
            _LOGGER.warning(
                "Dreame device discovery returned no devices for requested_region=%s "
                "active_region=%s country=%s",
                self._requested_region,
                self._region,
                self._country,
            )
        return records

    async def get_device_record(
        self, device_id: str, records: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Resolve an existing device even when the cloud list is empty.

        The direct info endpoint uses the same bearer session and backend.
        Never initialize an unknown model as a legacy device or substitute a
        different device returned by the server.
        """
        if records is None:
            records = await self.get_devices()
        record = next(
            (item for item in records if str(item.get("did")) == str(device_id)),
            {},
        )
        if record.get("model"):
            self.set_bind_domain(
                record.get("bindDomain") or record.get("bind_domain")
            )
            return record
        response = await self.get_device_info_full(device_id)
        data = response.get("data")
        if (
            response.get("code") not in (0, "0")
            or response.get("success") is False
            or not isinstance(data, dict)
            or str(data.get("did")) != str(device_id)
            or not data.get("model")
        ):
            raise DreameAPIError(
                "Saved Dreame device could not be resolved by list or device/info; "
                "check account access and cloud region"
            )
        self.set_bind_domain(data.get("bindDomain") or data.get("bind_domain"))
        return data

    @staticmethod
    def snapshot_from_record(d: dict[str, Any]) -> dict[str, Any]:
        """Extract the snapshot summary from a device-list or device/info record."""
        return {
            "battery": d.get("battery"),
            "status": d.get("latestStatus"),
            "online": d.get("online"),
            "model": d.get("model"),
            "name": (d.get("deviceInfo") or {}).get("displayName")
            or d.get("customName")
            or d.get("model"),
            "firmware": d.get("ver"),
            "mac": d.get("mac"),
        }

    async def get_device_snapshot(self, device_id: str) -> dict[str, Any]:
        """
        Return the cloud-cached state for a device (battery, status, online).
        This always works, even when the vacuum is docked/asleep, because it
        reads the last state the device reported to the cloud.
        """
        d = await self.get_device_record(device_id)
        return self.snapshot_from_record(d)

    async def get_status_props(
        self, device_id: str, keys: list[str]
    ) -> dict[str, Any]:
        """Read cloud-cached property values, see get_status_rows."""
        rows = await self.get_status_rows(device_id, keys)
        return {key: value for key, (value, _updated) in rows.items()}

    async def get_status_rows(
        self, device_id: str, keys: list[str]
    ) -> dict[str, tuple[Any, Any]]:
        """
        Read cloud-cached properties by key ("siid.piid").
        Uses /dreame-user-iot/iotstatus/props, which works on this model (unlike
        the realtime get_properties RPC that returns null). Returns {key: (value,
        date)} with values parsed to native types (int / list) and the date as the
        cloud sent it, None without one. Keys never reported are simply absent.
        """
        # The endpoint expects keys as a single comma-separated string.
        payload = {"did": str(device_id), "keys": ",".join(keys)}
        result = await self._authed_post(
            self._base_url + ENDPOINTS["status_props"], payload
        )

        out: dict[str, tuple[Any, Any]] = {}
        items = result.get("data")
        if not isinstance(items, list):
            return out
        for item in items:
            if not isinstance(item, dict):
                continue
            key = item.get("key")
            if not isinstance(key, str) or "value" not in item:
                continue
            out[key] = (_parse_prop_value(item["value"]), item.get("updateDate"))
        return out

    async def get_properties(
        self, device_id: str, props: list[dict[str, int]]
    ) -> list[dict[str, Any]]:
        """
        Fetch device properties.
        props: list of {siid, piid} dicts
        Returns list of {siid, piid, value, code} dicts.
        """
        result = await self._get_properties_result(device_id, props)
        return self._normalize_property_rows(result)

    async def read_properties(
        self,
        device_id: str,
        keys: list[tuple[int, int]],
        *,
        chunk_size: int = 10,
        attempts: int = 3,
    ) -> dict[tuple[int, int], Any]:
        """Read properties directly from the device, as the app does when it
        opens a settings page (the cloud cache never holds most settings).

        Verified on an H14 Pro: batches of 50 time out (cloud code 80001) while
        batches of 10 answer, even when the device reports standby. A batch that
        times out is retried after a short pause. Never raises for a batch:
        unanswered keys are simply absent from the result.
        """
        values: dict[tuple[int, int], Any] = {}
        for start in range(0, len(keys), chunk_size):
            chunk = [{"siid": s, "piid": p} for s, p in keys[start : start + chunk_size]]
            result: dict[str, Any] = {}
            for attempt in range(1, attempts + 1):
                try:
                    result = await self._get_properties_result(device_id, chunk)
                except DreameAuthError:
                    raise
                except DreameAPIError as err:
                    _LOGGER.debug("Direct property read failed: %s", err)
                    result = {}
                    break
                if _parse_prop_value(result.get("code")) not in _UNCONFIRMED_TOP_CODES:
                    break
                if attempt < attempts:
                    await asyncio.sleep(2 * attempt)
            for row in self._normalize_property_rows(result):
                if row.get("code") != 0 or row.get("value") is None:
                    continue
                try:
                    values[(int(row["siid"]), int(row["piid"]))] = row["value"]
                except (KeyError, TypeError, ValueError):
                    continue
        return values

    async def probe_properties(
        self, device_id: str, keys: list[tuple[int, int]]
    ) -> tuple[int | str | None, dict[tuple[int, int], tuple[int | str | None, Any]]]:
        """Ask the device once for a few properties, for the diagnostics.

        Returns the cloud's answer code and {(siid, piid): (code, value)}. Unlike
        read_properties, a refused property is kept: its code tells that the
        model does not have it. Rows that were not asked for are dropped.
        """
        result = await self._get_properties_result(
            device_id, [{"siid": s, "piid": p} for s, p in keys]
        )
        asked = set(keys)
        rows: dict[tuple[int, int], tuple[int | str | None, Any]] = {}
        for row in self._normalize_property_rows(result):
            pair = (row.get("siid"), row.get("piid"))
            if pair in asked:
                rows[pair] = (self._result_code(row.get("code")), row.get("value"))
        return self._result_code(result.get("code")), rows

    async def _get_properties_result(
        self, device_id: str, props: list[dict[str, int]]
    ) -> dict[str, Any]:
        """Send one get_properties RPC and return the raw cloud answer."""
        url = self._send_command_url()

        did = str(device_id)
        req_id = _random_request_id()
        # Match Dreamehome's Model.getProps request rows. Keep response values
        # normalized so string-encoded enums cannot overwrite valid cached ints.
        params = [
            {"did": did, "siid": p["siid"], "piid": p["piid"]}
            for p in props
        ]

        payload = {
            "did": did,
            "id": req_id,
            "data": {
                "did": did,
                "id": req_id,
                "method": "get_properties",
                "params": params,
                "from": "100000",
            },
        }

        return await self._authed_post(url, payload)

    @staticmethod
    def _normalize_property_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
        """Extract get_properties rows with values parsed to native types."""
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            return []
        rows = data.get("result")
        if not isinstance(rows, list):
            return []
        normalized: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = dict(row)
            for field in ("siid", "piid", "code"):
                if field in item:
                    item[field] = _parse_prop_value(item[field])
            if "value" in item:
                item["value"] = _parse_prop_value(item["value"])
            normalized.append(item)
        return normalized

    @staticmethod
    def _result_code(raw: Any) -> int | str | None:
        """Return a result code, never another text from the answer."""
        parsed = _parse_prop_value(raw)
        return parsed if parsed is None or type(parsed) is int else "invalid"

    @staticmethod
    def _answer_codes(result: Any) -> dict[str, Any]:
        """Return only the result codes of a set_properties answer."""
        code = DreameAPI._result_code
        if not isinstance(result, dict):
            return {"code": "invalid"}
        answer: dict[str, Any] = {"code": code(result.get("code"))}
        data = result.get("data")
        if not isinstance(data, dict):
            answer["data"] = type(data).__name__
            return answer
        answer["data_code"] = code(data.get("code"))
        rows = data.get("result")
        if not isinstance(rows, list):
            answer["rows"] = type(rows).__name__
            return answer
        answer["rows"] = [
            {
                "siid": code(row.get("siid")),
                "piid": code(row.get("piid")),
                "code": code(row.get("code")),
                # The app's marker for a setting the vacuum does not have.
                "unsupported": _parse_prop_value(row.get("value")) == -1,
            }
            if isinstance(row, dict)
            else "invalid"
            for row in rows
        ]
        return answer

    def _loggable_message(self, result: dict[str, Any], device_id: str) -> str:
        """Return the cloud's own message without the IDs it may repeat."""
        message = str(result.get("msg") or "")
        for identifier in (device_id, self.uid, self._username):
            if identifier:
                # Whole words only: a short ID must not cut other words.
                message = re.sub(
                    rf"(?<!\w){re.escape(str(identifier))}(?!\w)", "**REDACTED**", message
                )
        return message[:120]

    async def set_property(
        self, device_id: str, siid: int, piid: int, value: Any
    ) -> bool:
        """Set a single device property."""
        url = self._send_command_url()

        did = str(device_id)
        req_id = _random_request_id()
        payload = {
            "did": did,
            "id": req_id,
            "data": {
                "did": did,
                "id": req_id,
                "method": "set_properties",
                "params": [{"did": did, "siid": siid, "piid": piid, "value": value}],
                "from": "100000",
            },
        }

        result = await self._authed_post(url, payload)
        prop = f"{siid}.{piid}={value}"
        code = _parse_prop_value(result.get("code"))
        if code is not None and code != 0:
            if code in _UNCONFIRMED_TOP_CODES:
                # The cloud stopped waiting for the device (seen while it is
                # busy cleaning); the device usually still applies the
                # command, so keep it rather than report a failure.
                _LOGGER.warning(
                    "Dreame set_properties %s sent, but the device did not confirm in time (cloud code %s)",
                    prop, code,
                )
                return True
            _LOGGER.warning(
                "Dreame rejected set_properties %s (cloud code %s: %s)",
                prop, code, self._loggable_message(result, did),
            )
            return False
        # The cloud may answer an accepted command with "data": null
        results = (result.get("data") or {}).get("result") or []
        codes = [
            _parse_prop_value(r.get("code", -1)) if isinstance(r, dict) else -1
            for r in results
        ]
        if all(c in _SET_OK_ROW_CODES for c in codes):
            if 1 in codes:
                _LOGGER.debug("Dreame accepted set_properties %s, still being applied", prop)
            return True
        _LOGGER.warning("Dreame rejected set_properties %s (property codes %s)", prop, codes)
        return False

    async def set_h15_properties(
        self, device_id: str, properties: dict[tuple[int, int], int]
    ) -> bool:
        """Send one H15 app-style batch and require explicit acknowledgements.

        Kept separate from the existing H14 set_property path.
        """
        if not properties:
            return False
        did = str(device_id)
        req_id = _random_request_id()
        # The official Dreamehome plugin puts the device DID on every property
        # row (Model.createSetPropReq), in addition to the outer command DID.
        params = [
            {"did": did, "siid": siid, "piid": piid, "value": value}
            for (siid, piid), value in properties.items()
        ]
        result = await self._authed_post(
            self._send_command_url(),
            {
                "did": did, "id": req_id,
                "data": {
                    "did": did, "id": req_id, "method": "set_properties",
                    "params": params, "from": "100000",
                },
            },
        )
        self.last_set_answer = self._answer_codes(result)
        top_code = _parse_prop_value(result.get("code"))
        data = result.get("data")
        if not isinstance(data, dict):
            # Verified on a real H15 Pro Heat: the cloud answers code 80001
            # ("device may be offline, command timed out") even though the device
            # receives and executes the command. Single-property start/stop
            # commands on T16 can also answer {"code": 0, "data": null}.
            if top_code in _UNCONFIRMED_TOP_CODES:
                _LOGGER.warning(
                    "H15 set_properties sent; cloud timed out waiting for the device reply (%s)",
                    top_code,
                )
                return True
            if top_code == 0 and "code" in result and len(properties) == 1:
                return True
            _LOGGER.warning(
                "H15 set_properties was not acknowledged (code=%s, msg=%s)",
                top_code,
                self._loggable_message(result, did),
            )
            return False
        if top_code is not None and top_code != 0:
            _LOGGER.warning(
                "H15 set_properties rejected with top-level code=%s", top_code
            )
            return False
        outer_code = _parse_prop_value(data.get("code", 0))
        if outer_code in _UNCONFIRMED_TOP_CODES:
            _LOGGER.warning(
                "H15 set_properties sent; cloud timed out waiting for the device reply (%s)",
                outer_code,
            )
            return True
        rows = data.get("result") if outer_code == 0 else None
        if not isinstance(rows, list) or len(rows) != len(params):
            _LOGGER.warning(
                "H15 set_properties was not acknowledged (response_code=%s, expected_rows=%d, received_rows=%s)",
                outer_code, len(params), len(rows) if isinstance(rows, list) else "invalid",
            )
            return False
        returned: set[tuple[int, int]] = set()
        for row in rows:
            if (
                not isinstance(row, dict)
                or _parse_prop_value(row.get("code")) not in _SET_OK_ROW_CODES
                or _parse_prop_value(row.get("value")) == -1
            ):
                if isinstance(row, dict):
                    _LOGGER.warning(
                        "H15 set_properties rejected a row (siid=%s, piid=%s, code=%s, unsupported=%s)",
                        self._result_code(row.get("siid")),
                        self._result_code(row.get("piid")),
                        self._result_code(row.get("code")),
                        _parse_prop_value(row.get("value")) == -1,
                    )
                else:
                    _LOGGER.warning("H15 set_properties rejected a row (invalid)")
                return False
            if "siid" in row or "piid" in row:
                try:
                    pair = (int(_parse_prop_value(row["siid"])), int(_parse_prop_value(row["piid"])))
                except (KeyError, TypeError, ValueError):
                    return False
                if pair not in properties or pair in returned:
                    return False
                returned.add(pair)
        # Some cloud responses contain only code=0 in request order.
        return not returned or returned == set(properties)

    async def _ensure_logged_in(self) -> None:
        if self._access_token is None:
            async with self._login_lock:
                if self._access_token is None:
                    await self.login()
