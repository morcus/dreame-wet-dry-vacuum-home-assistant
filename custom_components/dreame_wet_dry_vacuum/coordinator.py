"""Data coordinator for Dreame wet & dry vacuum (MQTT push + HTTP seed)."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import DreameAPI, DreameAPIError, DreameAuthError, parse_cache_date
from .const import (
    CLEAN_COUNT_KEY,
    CONSUMABLE_MAX_KEYS,
    CONSUMABLE_SENSORS,
    DOMAIN,
    H14_ALERT_KEYS,
    H14_LIVE_KEYS,
    H15_BUTTON_COMMANDS,
    H15_DRY_STATES,
    H15_FOAMWASH_COMMAND_KEYS,
    H15_FOAMWASH_COMMANDS,
    H15_FOAMWASH_EXTRA_KEYS,
    H15_FOAMWASH_STATUS,
    H15_MIX_SENSOR_KEYS,
    H15_MIX_STATUS,
    H15_TARGETED_KEYS,
    H15_WASH_PAUSED_STATES,
    H15_WASH_STATES,
    KNOWN_BINARY_PROPS,
    KNOWN_MQTT_PROPS,
    KNOWN_NUMBER_PROPS,
    KNOWN_SELECT_PROPS,
    KNOWN_SWITCH_PROPS,
    KNOWN_TIME_PROPS,
    LAST_CLEAN_KEYS,
    MQTT_ONLY_KEYS,
    PRO_HEAT_TABLES,
    STATUS_GROUP,
    _current,
    build_h15_command_plan,
    build_h15_write_plan,
    build_schedule_day_plan,
    foamwash_command_settled,
)
from .dreame_mqtt import DreameMqttClient
from .models import ModelProfile, get_profile

_LOGGER = logging.getLogger(__name__)

HTTP_REFRESH = timedelta(minutes=5)
# H15 Pro FoamWash: some changes are not pushed through MQTT while the cloud
# already has them (issue #19), so read the cloud more often while it is in use.
_ACTIVE_REFRESH = timedelta(minutes=1)
_FOAMWASH_IDLE_STATUS = frozenset({None, 2, 3, 4, 7, 15})
# Seconds left to the vacuum to apply a setting before asking for its value.
# A vacuum that does not answer is asked again, a little later each time.
_READ_BACK_DELAYS = (4, 6, 10)
# T16: a cached setting replaces a known one only when it is newer by more than
# this, as the clocks of the cloud and of Home Assistant can differ a little.
_CACHE_DATE_MARGIN = timedelta(seconds=10)
# T16: settings asked in one direct read. Each answer is shown at once.
_T16_LIVE_CHUNK = 8
# Seconds between the checks of the activity after a command: a minute in total.
_STATE_CHECK_DELAYS = (6, 10, 15, 30)
_WRITE_HISTORY_SIZE = 50

_POLL_KEYS: list[str] = sorted(
    {
        f"{s}.{p}"
        for s, p in (
            set(KNOWN_MQTT_PROPS)
            | set(KNOWN_BINARY_PROPS)
            | set(KNOWN_SWITCH_PROPS)
            | set(KNOWN_NUMBER_PROPS)
            | set(KNOWN_SELECT_PROPS)
            | set(KNOWN_TIME_PROPS)
        )
        - MQTT_ONLY_KEYS
    }
    | set(CONSUMABLE_MAX_KEYS)
    # Remaining life of every consumable (7.7 is not a sensor property on the
    # H14 Pro, but the H14 Dual's back roller brush needs it).
    | {meta["left"] for meta in CONSUMABLE_SENSORS}
)

_H15_MIX_POLL_KEYS = {
    f"{s}.{p}": (s, p)
    for s, p in (*H15_MIX_SENSOR_KEYS, (4, 2), (6, 6), (19, 2))
    if (s, p) not in MQTT_ONLY_KEYS
}
_H15_FOAMWASH_POLL_KEYS = {
    **_H15_MIX_POLL_KEYS,
    **{f"{s}.{p}": (s, p) for s, p in H15_FOAMWASH_EXTRA_KEYS},
    # Not the lifting arm from the cache: writing one of its modes writes the
    # others back.
    **{
        f"{s}.{p}": (s, p)
        for s, p in sorted(PRO_HEAT_TABLES["h15_foamwash"].control_keys - {(24, 1)})
    },
}

# Expanded H15 discovery.
#
# The first mapping build and the explicit "Refresh mapping snapshot" button
# scan these ranges only. The normal 5-minute poll reads only properties that
# were actually discovered, so this does not create a permanent large poll.
#
# The Dreame common plugin defines services through at least SIID 26 and also
# contains SIID 100 (DeviceControl), so we deliberately include 1..40 + 100.
# PIID 120 covers the newly found H15 properties above the previous PIID-80
# limit (for example 1.81, 1.82 and 1.83).
_H15_SCAN_SIIDS: tuple[int, ...] = tuple(range(1, 41)) + (100,)
_H15_PIID_RANGE = range(1, 121)
_H15_DISCOVERY_CHUNK = 100
_H15_DIRECT_CHUNK = 50

# Settings values the device only reports when the app opens a settings page.
# They are cached across restarts so controls are not "unknown" after every
# restart. The lifting-arm bitfield (24.1) is deliberately excluded: writes to
# it are bit-merged, so a stale cached value must never be used as a base.
_H15_PERSIST_EXCLUDE: set[tuple[int, int]] = {(24, 1)}
_H15_CACHE_KEYS = tuple(
    f"{s}.{p}" for s, p in H15_TARGETED_KEYS if (s, p) not in _H15_PERSIST_EXCLUDE
)
_H15_SETTINGS_SAVE_DELAY = 10
# Values the app assumes when the device never reports them
# (HomePage registerDeviceData). 26.2 Smart Moisture Protection: 0 = on.
_H15_APP_DEFAULTS: dict[tuple[int, int], Any] = {(26, 2): 0}
_H15_EXTRAS_INTERVAL = timedelta(hours=1)
_H15_SESSION_DUR_PIIDS = (189, 190, 191)


class DreameWetDryCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Hold live device state from MQTT plus cloud polling."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: DreameAPI,
        device_id: str,
        device_info: dict[str, Any],
        profile: ModelProfile | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            # Home Assistant logs this name with every failed update, so it
            # holds the model, never the device ID.
            name=f"{DOMAIN} {device_info.get('model') or 'unknown model'}",
            update_interval=None,
        )
        self.api = api
        self.device_id = str(device_id)
        self.device_info_raw = device_info
        self.snapshot: dict[str, Any] = {}
        self.cloud_available = True
        self._initial_record_used = False
        self.props: dict[tuple[int, int], Any] = {}
        self.new_prop_callback: Callable[[set[tuple[int, int]]], None] | None = None
        self.mqtt: DreameMqttClient | None = None
        # Set when Home Assistant stops or the entry unloads; late MQTT
        # callbacks must then not touch the (possibly closed) event loop.
        self.stopping = False
        self._unsub_poll: Callable[[], None] | None = None

        self._model = str(device_info.get("model") or "")
        self.profile = profile if profile is not None else get_profile(self._model)
        # "profile" option the entry was set up with (None = automatic).
        self.profile_option: str | None = None
        self._is_h15 = self.profile.key == "h15_pro_heat"
        self._is_t16 = self.profile.is_t16
        self._is_pro_heat = self._is_h15 or self._is_t16 or self.is_h15_pro
        # Mix command confirmation needs fresh status and tank readings. MQTT
        # messages received during a poll take precedence over the cloud cache.
        self._mix_seen: set[tuple[int, int]] = set()
        # Number of cleans when each last-clean value was accepted.
        self._last_clean_counts: dict[tuple[int, int], Any] = {}
        self._polls_skipped = 0
        self._h15_discovery_done = False
        self._h15_poll_keys: list[str] = []

        self._h15_write_lock = asyncio.Lock()
        # Latest H15 / T16 writes and the cloud's answers, for the diagnostics.
        self.write_history: deque[dict[str, Any]] = deque(maxlen=_WRITE_HISTORY_SIZE)
        # Values read by the previous diagnostics download, to compare with.
        self.diagnostics_scans: dict[str, tuple[datetime, dict[tuple[int, int], Any]]] = {}
        # Every answer the vacuum gave to these downloads: (code, value).
        self.diagnostics_answers: dict[tuple[int, int], tuple[Any, Any]] = {}
        self.diagnostics_task: asyncio.Task | None = None
        # What the app shows for this model: read once, by the first download.
        self.app_settings: dict[str, Any] | None = None
        self.app_settings_task: asyncio.Task | None = None
        self._h15_discovery_lock = asyncio.Lock()
        store_suffix = "t16_settings" if self._is_t16 else "h15_settings"
        self._h15_settings_store: Store = Store(
            hass, 1, f"{DOMAIN}.{device_id}.{store_suffix}"
        )
        self._h15_settings_restored = False
        self.h15_app_defaults: set[tuple[int, int]] = set()
        self.h15_clean_stats: dict[str, Any] = {}
        self.h15_firmware: dict[str, Any] = {}
        self._h15_extras_at: datetime | None = None
        self._h15_extras_task: asyncio.Task | None = None
        self._h14_live_task: asyncio.Task | None = None
        self._foamwash_read_task: asyncio.Task | None = None
        self._foamwash_read_at: datetime | None = None
        self._foamwash_check_task: asyncio.Task | None = None
        self._prop_seq = 0
        self._prop_updated_seq: dict[tuple[int, int], int] = {}
        self._mqtt_state_at: dict[tuple[int, int], datetime] = {}
        # Settings whose value came from the device (direct read or MQTT) or
        # from a write accepted through HA. The cloud cache keeps stale values
        # for these (often the last command sent), so it only fills settings
        # the device has not reported yet.
        self._trusted_keys: set[tuple[int, int]] = set()
        # When each of these values was received, and the last date seen in the
        # cache for each setting: tells a newer cached value (see _newer_in_cache).
        self._known_at: dict[tuple[int, int], datetime] = {}
        self._cache_dates: dict[tuple[int, int], datetime] = {}
        # Write counter, and the counter value of each key's last write: a
        # direct read started before a write must not restore the old value.
        self._write_seq = 0
        self._written_seq: dict[tuple[int, int], int] = {}

    @property
    def model(self) -> str:
        """Return the Dreame model identifier."""
        return self._model

    @property
    def is_h15_pro_heat(self) -> bool:
        """Return whether this coordinator is for the H15 Pro Heat profile."""
        return self._is_h15

    @property
    def is_t16(self) -> bool:
        """Return whether this coordinator is for a model of the T16 family."""
        return self._is_t16

    @property
    def is_pro_heat(self) -> bool:
        """Return whether this coordinator uses the Pro Heat (H15 / T16) engine."""
        return self._is_pro_heat

    @property
    def is_h15_pro(self) -> bool:
        """Return whether this entry uses the H15 Pro profile."""
        return self.profile.key == "h15_pro"

    @property
    def is_pro_heat_translated(self) -> bool:
        """Return whether a Pro Heat engine model has translated entity names.

        The H15 Pro Heat keeps the English names it had first.
        """
        return self._is_t16 or self.is_h15_pro

    @property
    def is_h15_mix(self) -> bool:
        """Return whether this entry uses the H15 Mix profile."""
        return self.profile.key == "h15_mix"

    @property
    def is_h15_foamwash(self) -> bool:
        """Return whether this entry uses the H15 Pro FoamWash profile."""
        return self.profile.key == "h15_foamwash"

    @property
    def has_mix_layout(self) -> bool:
        """Return whether the model reports the H15 Mix telemetry layout."""
        return self.is_h15_mix or self.is_h15_foamwash

    @property
    def mix_status_table(self) -> dict[int, str]:
        """Return the 2.1 status table of a model with the H15 Mix layout."""
        return H15_FOAMWASH_STATUS if self.is_h15_foamwash else H15_MIX_STATUS

    @property
    def mix_state_fresh(self) -> bool:
        """Both safety inputs have been observed since the last poll began."""
        return {(2, 1), (4, 2)} <= self._mix_seen

    @property
    def is_generic(self) -> bool:
        """Return whether this coordinator uses the read-only generic profile."""
        return self.profile.key == "generic"

    @callback
    def start_polling(self) -> None:
        """Start the fixed-interval safety-net poll."""
        self._unsub_poll = async_track_time_interval(
            self.hass,
            self._async_scheduled_poll,
            _ACTIVE_REFRESH if self.is_h15_foamwash else HTTP_REFRESH,
        )

    @callback
    def stop_polling(self) -> None:
        """Stop the fixed-interval poll."""
        if self._unsub_poll:
            self._unsub_poll()
            self._unsub_poll = None

    async def _async_scheduled_poll(self, _now: datetime) -> None:
        if self.is_h15_foamwash and not self._foamwash_in_use():
            self._polls_skipped += 1
            if self._polls_skipped < HTTP_REFRESH // _ACTIVE_REFRESH:
                return
        self._polls_skipped = 0
        await self.async_refresh()

    def _foamwash_in_use(self) -> bool:
        """Return whether the vacuum is working or has just sent a message."""
        if self.props.get((2, 1)) not in _FOAMWASH_IDLE_STATUS:
            return True
        last = max(self._mqtt_state_at.values(), default=None)
        return last is not None and datetime.now(UTC) - last < HTTP_REFRESH

    def _start_background(self, coro, name: str):
        """Start a task tied to the config entry, so a reload or unload cancels
        it instead of leaving it running against the old coordinator."""
        entry = getattr(self, "config_entry", None)
        if entry is not None and hasattr(entry, "async_create_background_task"):
            return entry.async_create_background_task(self.hass, coro, name)
        return self.hass.async_create_background_task(coro, name)

    @callback
    def _schedule_h14_live_read(self) -> None:
        """Read the H14 settings and alerts without holding up a refresh.

        A device that answers slowly (cloud code 80001, retried per batch) can
        make a full read last minutes. Run inline, that kept the entry stuck
        in "Initializing" after a reload. Entities get the values when the
        read finishes; unanswered keys keep their last known value.
        """
        task = self._h14_live_task
        if task is not None and not task.done():
            return
        self._h14_live_task = self._start_background(
            self._async_h14_live_read(self._write_seq), "dreame_h14_live_read"
        )

    async def _async_h14_live_read(self, started_seq: int) -> None:
        """Merge a direct read scheduled when the write counter was started_seq."""
        start_seq = self._prop_seq
        try:
            live = await self.api.read_properties(
                self.device_id, [*H14_ALERT_KEYS, *H14_LIVE_KEYS]
            )
        except Exception as err:  # noqa: BLE001 - best effort; the poll reports auth errors
            _LOGGER.debug("H14 direct settings read failed (non-fatal): %s", err)
            return
        if not live or self.stopping:
            return
        # A key written through HA after this read was scheduled may have
        # been answered with its old value: keep the written one. Same for a
        # value the vacuum pushed during the read.
        live = {
            key: value
            for key, value in live.items()
            if self._written_seq.get(key, 0) <= started_seq
            and self._prop_updated_seq.get(key, 0) <= start_seq
        }
        if not live:
            return
        self.props.update(live)
        self._trusted_keys.update(live)
        self.async_set_updated_data(self._build_data())

    async def async_shutdown(self) -> None:
        self.stopping = True
        self.stop_polling()
        await super().async_shutdown()

    async def async_on_ha_stop(self, _event: Any) -> None:
        """Stop the MQTT thread before Home Assistant closes its event loop."""
        self.stopping = True
        self.stop_polling()
        if self.mqtt:
            await self.hass.async_add_executor_job(self.mqtt.stop)

    def start_mqtt(self) -> None:
        """Create and start the MQTT client.

        This performs blocking SSL setup and is called from an executor.
        """
        snap = self.device_info_raw
        bind = snap.get("bindDomain") or snap.get("bind_domain")
        if not bind or not self.api.uid or not self.api.access_token:
            _LOGGER.info("Device metadata/session missing MQTT parameters; using HTTP polling")
            return

        self.mqtt = DreameMqttClient(
            uid=self.api.uid,
            access_token=self.api.access_token,
            device_id=self.device_id,
            model=snap.get("model", ""),
            bind_domain=bind,
            on_update=self._handle_mqtt_update,
            # The status topic contains the account's cloud region; it must
            # match the backend actually in use (not always "eu").
            region=self.api.region,
        )
        self.mqtt.start()

    async def async_set_prop(self, siid: int, piid: int, value: Any) -> bool:
        """Write a property, then optimistically update state on success."""
        if not self.profile.writable:
            raise HomeAssistantError("This model is read-only in this integration")
        ok = await self.api.set_property(self.device_id, siid, piid, value)
        if ok:
            key = (siid, piid)
            self._write_seq += 1
            self._written_seq[key] = self._write_seq
            self._trusted_keys.add(key)
            self.props[key] = value
            self.async_set_updated_data(self._build_data())
        else:
            _LOGGER.warning(
                "set_property %s.%s=%s rejected by device", siid, piid, value
            )
        return ok

    async def _async_send_h15_batch(self, plan: dict[tuple[int, int], int]) -> bool:
        """Send a batch and note the cloud's answer for the diagnostics."""
        record: dict[str, Any] = {
            "at": datetime.now(UTC),
            "props": dict(plan),
            "confirmed": False,
            "answer": None,
        }
        self.write_history.append(record)
        self.api.last_set_answer = None
        try:
            ok = await self.api.set_h15_properties(self.device_id, plan)
        except Exception as err:
            record["answer"] = {"error": type(err).__name__}
            raise
        record["confirmed"] = bool(ok)
        record["answer"] = self.api.last_set_answer
        return ok

    def _schedule_read_back(self, plan: dict[tuple[int, int], int]) -> None:
        """Check the batch just written, on the models that need it."""
        if self.profile.settings.read_back:
            self._start_background(
                self._async_read_back(self.write_history[-1], set(plan), self._prop_seq),
                "dreame_read_back",
            )

    async def _async_read_back(
        self, record: dict[str, Any], keys: set[tuple[int, int]], start_seq: int
    ) -> None:
        """Ask the device for the settings just written, once it applied them.

        A value changed again since the write (start_seq) is never replaced, nor
        asked for: the answer would be about the newer change.
        """
        values: dict[tuple[int, int], Any] = {}
        codes: dict[tuple[int, int], Any] = {}
        for delay in _READ_BACK_DELAYS:
            await asyncio.sleep(delay)
            async with self._h15_write_lock:
                # Checked under the lock: another write may have just ended.
                missing = {
                    key
                    for key in keys - values.keys() - codes.keys()
                    if self._prop_updated_seq.get(key, 0) <= start_seq
                }
                if self.stopping or not missing:
                    break
                try:
                    rows = await self.api.get_properties(
                        self.device_id,
                        [{"siid": s, "piid": p} for s, p in sorted(missing)],
                    )
                except Exception as err:  # noqa: BLE001 - best effort, the poll reports errors
                    _LOGGER.debug("Read-back after a write failed (non-fatal): %s", err)
                    record["read_back_error"] = type(err).__name__
                    return
            answered: dict[tuple[int, int], Any] = {}
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                key = (row.get("siid"), row.get("piid"))
                if key not in missing:
                    continue
                if row.get("code") == 0 and row.get("value") is not None:
                    answered[key] = row["value"]
                else:
                    codes[key] = row.get("code")
            values.update(answered)
            if self.stopping:
                break
            if answered:
                new_keys = self._apply_h15_values(
                    {f"{s}.{p}": v for (s, p), v in answered.items()}, min_seq=start_seq
                )
                if new_keys and self.new_prop_callback:
                    self.new_prop_callback(new_keys)
                self.async_set_updated_data(self._build_data())
            if not keys - values.keys() - codes.keys():
                break
        record["read_back"] = values
        record["read_back_codes"] = codes

    async def async_set_h15_setting(
        self, key: tuple[int, int], value: int, *, arm_bit: int | None = None
    ) -> None:
        """Write a Pro Heat setting batch without using legacy H14 mappings."""
        if not self.profile.writable:
            raise HomeAssistantError("This model is read-only in this integration")
        if self.profile.settings is None:
            raise ValueError("H15 controls cannot write to this device model")
        async with self._h15_write_lock:
            if arm_bit is not None or key == (24, 1):
                # Refresh the shared bitfield when live RPC is available.
                # A sleeping device may return no value; never invent a default.
                await self._async_read_control_properties({(24, 1)})
            if key in {(16, 1), (16, 2), (16, 7), (16, 8)}:
                # Not every model has the hot water mode (16.8).
                await self._async_read_control_properties(
                    {(16, 1), (16, 2)}
                    | ({(16, 8)} & self.profile.settings.select_settings.keys())
                )
            if key in {(1, 8), (1, 10), (1, 81), (1, 82), (1, 75), (1, 83)}:
                await self._async_read_control_properties({(1, 8), (1, 10), (1, 81), (1, 82), (1, 75), (1, 83)})
            if key in {(1, 76), (1, 77)}:
                await self._async_read_control_properties({(1, 76), (1, 77)})
            plan = build_h15_write_plan(
                key, value, self.props, arm_bit=arm_bit, tables=self.profile.settings
            )
            before = {pair: self.props.get(pair) for pair in plan}
            start_seq = self._prop_seq
            ok = await self._async_send_h15_batch(plan)
            if not ok:
                raise HomeAssistantError(
                    f"Dreame did not confirm the {self.profile.name} setting change; refresh the device and retry"
                )
            new_keys = self._apply_written_values(plan, before, start_seq)
            self._schedule_read_back(plan)
            if new_keys and self.new_prop_callback:
                self.new_prop_callback(new_keys)
            self.async_set_updated_data(self._build_data())

    def _apply_written_values(
        self,
        plan: dict[tuple[int, int], int],
        before: dict[tuple[int, int], Any],
        start_seq: int,
    ) -> set[tuple[int, int]]:
        """Apply a confirmed batch, except what the vacuum changed meanwhile.

        A write can take 15 seconds. The batch also repeats settings the user
        did not change: when the vacuum pushed a new value for one of them
        during the write, that value is the real one (issue #19).
        """
        return self._apply_h15_values(
            {
                f"{s}.{p}": value
                for (s, p), value in plan.items()
                if value != before[(s, p)]
                or self._prop_updated_seq.get((s, p), 0) <= start_seq
            },
            authoritative=True,
        )

    async def _async_read_control_properties(self, keys: set[tuple[int, int]]) -> None:
        """Read targeted state without inventing command results or counters.

        What was read is shown at once: the caller may then refuse the change,
        or have nothing to send.
        """
        rows = await self.api.get_properties(
            self.device_id, [{"siid": siid, "piid": piid} for siid, piid in sorted(keys)]
        )
        values = {}
        for row in rows:
            if not isinstance(row, dict) or row.get("code") != 0:
                continue
            key = (row.get("siid"), row.get("piid"))
            if key in keys and row.get("value") is not None:
                values[f"{key[0]}.{key[1]}"] = row["value"]
        new_keys = self._apply_h15_values(values, authoritative=True)
        if self.stopping:
            return
        if new_keys and self.new_prop_callback:
            self.new_prop_callback(new_keys)
        data = self._build_data()
        if data != self.data:
            self.async_set_updated_data(data)

    async def async_set_h15_schedule_day(self, day: int, enabled: bool) -> None:
        if not self.profile.writable:
            raise HomeAssistantError("This model is read-only in this integration")
        if self.profile.settings is None:
            raise ValueError("H15 schedules cannot write to this model")
        async with self._h15_write_lock:
            await self._async_read_control_properties({(1, 76), (1, 77)})
            plan = build_schedule_day_plan(day, enabled, self.props)
            before = {pair: self.props.get(pair) for pair in plan}
            start_seq = self._prop_seq
            if not await self._async_send_h15_batch(plan):
                raise HomeAssistantError("Dreame did not confirm the schedule change")
            self._apply_written_values(plan, before, start_seq)
            # Not read back: the days share one value, and an old one read too early
            # would be written again with the next day.
            self.async_set_updated_data(self._build_data())

    async def async_send_h15_command(self, command: str) -> None:
        """Send an app command and then read device state, never fake a reset."""
        if not self.profile.writable:
            raise HomeAssistantError("This model is read-only in this integration")
        if (
            self.profile.settings is None
            or command not in H15_BUTTON_COMMANDS
            or (self.is_h15_foamwash and command not in H15_FOAMWASH_COMMANDS)
            or command not in (self.profile.settings.commands or H15_BUTTON_COMMANDS)
        ):
            raise ValueError("Unsupported command for this model")
        meta = H15_BUTTON_COMMANDS[command]
        keys = ({(10, 1)} if "move" in meta else {meta["remaining"], meta["maximum"]} if "reset" in meta
                else H15_FOAMWASH_COMMAND_KEYS if self.is_h15_foamwash
                else {(1, 28), (1, 8), (1, 10), (3, 1), (4, 1), (4, 2)})
        async with self._h15_write_lock:
            await self._async_read_control_properties(keys)
            if "move" in meta and (self.snapshot or self.device_info_raw).get("online") is not True:
                raise HomeAssistantError("Movement requires an online device")
            plan = build_h15_command_plan(
                command, self.props, profile_key=self.profile.key
            )
            if "move" in meta:
                try:
                    if not await self._async_send_h15_batch(plan):
                        raise HomeAssistantError("Dreame rejected the movement command")
                    await asyncio.sleep(0.3)
                finally:
                    # Finish the stop RPC even if the button task was cancelled.
                    stop_task = asyncio.create_task(self._async_send_h15_batch({meta["move"]: 0}))
                    try:
                        stopped = await asyncio.shield(stop_task)
                    except asyncio.CancelledError:
                        await stop_task
                        raise
                    if not stopped:
                        raise HomeAssistantError("Dreame did not acknowledge stopping movement")
            elif not await self._async_send_h15_batch(plan):
                raise HomeAssistantError("Dreame rejected the command; refresh the device and retry")
            try:
                await self._async_read_control_properties(keys)
            except DreameAPIError as err:
                _LOGGER.debug("Command accepted, awaiting telemetry: %s", err)
            self.async_set_updated_data(self._build_data())
        if self.is_h15_foamwash and "reset" not in meta:
            # Not every state change is pushed (issue #19): keep asking a while.
            if self._foamwash_check_task is not None:
                self._foamwash_check_task.cancel()
            self._foamwash_check_task = self._start_background(
                self._async_foamwash_state_check(command), "dreame_foamwash_state_check"
            )

    async def _async_foamwash_state_check(self, command: str) -> None:
        """Read the activity until it shows the command, for about a minute."""
        for delay in _STATE_CHECK_DELAYS:
            await asyncio.sleep(delay)
            if self.stopping or foamwash_command_settled(command, self.props.get((2, 1))):
                return
            await self._async_read_foamwash_state()

    async def _async_read_foamwash_state(self) -> None:
        """Ask the vacuum for its activity, or the cloud when it does not answer."""
        start_seq = self._prop_seq
        try:
            await self._async_read_control_properties({(2, 1), (4, 2)})
        except Exception as err:  # noqa: BLE001 - best effort, the poll reports errors
            _LOGGER.debug("State check after a command failed (non-fatal): %s", err)
        if self._prop_updated_seq.get((2, 1), 0) <= start_seq and not self.stopping:
            try:
                cached = await self.api.get_status_props(self.device_id, ["2.1", "4.2"])
            except Exception as err:  # noqa: BLE001 - best effort, the poll reports errors
                _LOGGER.debug("Cloud state check failed (non-fatal): %s", err)
            else:
                # A value pushed during this read is newer (min_seq).
                self._apply_h15_values(cached, min_seq=start_seq, from_cache=True)
        if not self.stopping:
            self.async_set_updated_data(self._build_data())

    async def async_set_t16_task(self, task: str, enabled: bool) -> str | None:
        """Start or stop self-cleaning or drying via a single switch."""
        if not self.profile.writable:
            raise HomeAssistantError("This model is read-only in this integration")
        if not self._is_t16 or task not in {"self_clean", "drying"}:
            raise ValueError("Unsupported task switch for this model")
        keys = {(1, 28), (1, 8), (1, 10), (3, 1), (4, 1), (4, 2)}
        running_states = (
            H15_WASH_STATES | H15_WASH_PAUSED_STATES
            if task == "self_clean"
            else H15_DRY_STATES
        )
        async with self._h15_write_lock:
            try:
                await self._async_read_control_properties(keys)
            except DreameAPIError:
                if (1, 28) not in self.props:
                    raise
            state = _current(self.props, (1, 28))
            if enabled:
                if state in running_states:
                    return None
                command = (
                    "start_self_clean" if task == "self_clean" else "start_self_dry"
                )
            else:
                if state not in running_states:
                    return None
                command = (
                    "stop_self_clean" if task == "self_clean" else "stop_self_dry"
                )
            plan = build_h15_command_plan(
                command, self.props, profile_key=self.profile.key
            )
            ok = await self._async_send_h15_batch(plan)
            if not ok:
                # An asynchronous start/stop on a sleeping dock can start on the
                # MCU even when the cloud proxy fails to return a clean row ack;
                # check live state after a brief settle before surfacing an error.
                await asyncio.sleep(1.5)
                try:
                    await self._async_read_control_properties(keys)
                except DreameAPIError as err:
                    _LOGGER.debug("Command verification read failed: %s", err)
                now_running = self.props.get((1, 28)) in running_states
                if now_running != enabled:
                    raise HomeAssistantError(
                        "Dreame rejected the command; refresh the device and retry"
                    )
                self.async_set_updated_data(self._build_data())
                return command
            self._schedule_t16_task_settled_check(running_states, enabled)
            return command

    def _schedule_t16_task_settled_check(
        self, running_states: set[int], expected: bool
    ) -> None:
        task = getattr(self, "_t16_task_verify", None)
        if task is not None and not task.done():
            task.cancel()
        self._t16_task_verify = self._start_background(
            self._async_verify_t16_task_settled(running_states, expected),
            "dreame_t16_task_verify",
        )

    async def _async_verify_t16_task_settled(
        self, running_states: set[int], expected: bool
    ) -> None:
        await asyncio.sleep(5)
        if self.stopping or (self.props.get((1, 28)) in running_states) == expected:
            return
        try:
            async with self._h15_write_lock:
                if (self.props.get((1, 28)) in running_states) == expected:
                    return
                await self._async_read_control_properties({(1, 28), (4, 1), (4, 2)})
                self.async_set_updated_data(self._build_data())
        except Exception as err:  # noqa: BLE001 - best-effort fallback if MQTT dropped
            _LOGGER.debug("T16 post-command state check skipped: %s", err)

    def _handle_mqtt_update(self, state: dict[tuple[int, int], Any]) -> None:
        """Receive an MQTT update from the MQTT thread."""
        loop = self.hass.loop
        if self.stopping or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._apply_mqtt_state, dict(state))
        except RuntimeError:
            # The loop may close between the check and scheduling.
            if not loop.is_closed():
                raise

    @callback
    def _apply_mqtt_state(self, state: dict[tuple[int, int], Any]) -> None:
        """Apply MQTT properties on the Home Assistant event loop."""
        if self.stopping:
            return
        now = datetime.now(UTC)
        if self.has_mix_layout:
            state = self._drop_unchanged_clean(state)
        self._prop_seq += 1
        for pair in state:
            self._prop_updated_seq[pair] = self._prop_seq
            self._mqtt_state_at[pair] = now
            self._known_at[pair] = now
        new_keys = set(state) - set(self.props)
        self.props.update(state)
        if self.has_mix_layout:
            self._mix_seen.update(state)
        # Pushed by the device itself: newer than anything in the cloud cache.
        self._trusted_keys.update(state)
        self.h15_app_defaults.difference_update(state)

        if self._is_pro_heat:
            for siid, piid in sorted(state):
                key = f"{siid}.{piid}"
                if key not in self._h15_poll_keys:
                    self._h15_poll_keys.append(key)
            self._h15_poll_keys.sort(key=self._property_sort_key)
            if any(self._h15_is_persisted(pair) for pair in state):
                self._schedule_h15_settings_save()

        if new_keys and self.new_prop_callback:
            self.new_prop_callback(new_keys)

        self.async_set_updated_data(self._build_data())
        if self._is_pro_heat:
            self._schedule_h15_awake_refresh()
        elif self.is_h15_foamwash:
            if any(self._h15_is_persisted(pair) for pair in state):
                self._schedule_h15_settings_save()
            self._schedule_foamwash_settings_read()

    @callback
    def _schedule_foamwash_settings_read(self) -> None:
        """Read the settings from the vacuum itself, at most every 10 minutes.

        The cloud cache can hold old settings, and never gives the lifting arm.
        """
        task = self._foamwash_read_task
        if task is not None and not task.done():
            return
        now = datetime.now(UTC)
        gap = timedelta(minutes=30 if self.props.get((2, 1)) in (2, 7) else 10)
        if self._foamwash_read_at is not None and now - self._foamwash_read_at < gap:
            return
        self._foamwash_read_at = now
        self._foamwash_read_task = self._start_background(
            self._async_foamwash_settings_read(), "dreame_foamwash_settings_read"
        )

    async def _async_foamwash_settings_read(self) -> None:
        start_seq = self._prop_seq
        try:
            live = await self.api.read_properties(
                self.device_id, sorted(self.profile.settings.control_keys)
            )
        except Exception as err:  # noqa: BLE001 - best effort; the poll reports auth errors
            _LOGGER.debug("FoamWash settings read failed (non-fatal): %s", err)
            return
        if not live or self.stopping:
            return
        # A setting pushed or written during this read is newer (min_seq).
        self._apply_h15_values(
            {f"{s}.{p}": value for (s, p), value in live.items()}, min_seq=start_seq
        )
        self.async_set_updated_data(self._build_data())

    def _drop_unchanged_clean(
        self, values: dict[tuple[int, int], Any]
    ) -> dict[tuple[int, int], Any]:
        """Leave out a new last clean when the number of cleans did not change.

        Asked while idle, the vacuum can answer its own clock as the start of the
        last clean, and 0 as its duration. The duration may still grow.
        """
        if values.get((1, 64)) in (0, "0"):
            # No real clean lasts 0 seconds: the start that comes with it is wrong.
            values = {pair: v for pair, v in values.items() if pair not in LAST_CLEAN_KEYS}
        count = values.get(CLEAN_COUNT_KEY)
        if count is None:
            count = self.props.get(CLEAN_COUNT_KEY)
        if count is None:
            return values
        kept = dict(values)
        for pair in LAST_CLEAN_KEYS & values.keys():
            known, new = self.props.get(pair), values[pair]
            if known is not None and self._last_clean_counts.get(pair) == count:
                grows = (
                    pair == (1, 64)
                    and isinstance(known, int)
                    and isinstance(new, int)
                    and new > known
                )
                if new != known and not grows:
                    del kept[pair]
            elif new != known:
                # The same value can be a late cache: wait for the new one.
                self._last_clean_counts[pair] = count
        return kept

    @callback
    def _schedule_h15_awake_refresh(self) -> None:
        """Read app-only settings live while the unit is awake (read-only).

        The cloud cache never holds H15 settings or consumable max life; the app
        reads them with get_properties when a page opens. An MQTT push means the
        unit is online, so retry the same targeted read, throttled.
        """
        task = getattr(self, "_h15_awake_task", None)
        if task is not None and not task.done():
            return
        now = datetime.now(UTC)
        if self._is_t16:
            sleeping = self.props.get((1, 28)) in (None, 2, 7, "2", "7")
            was_sleeping = getattr(self, "_h15_awake_was_sleeping", False)
            self._h15_awake_was_sleeping = sleeping
            woke_up = was_sleeping and not sleeping
            gap = timedelta(minutes=15 if sleeping else 4)
        else:
            sleeping = self.props.get((1, 28)) in (7, "7")
            woke_up = False
            gap = timedelta(minutes=30 if sleeping else 10)
        last = getattr(self, "_h15_awake_at", None)
        if not woke_up and last is not None and now - last < gap:
            return
        self._h15_awake_at = now
        self._h15_awake_task = self._start_background(
            self._async_t16_awake_refresh()
            if self._is_t16
            else self._async_h15_awake_refresh(),
            "dreame_h15_awake_refresh",
        )

    async def _async_t16_awake_refresh(self) -> None:
        """Read the T16 settings in small groups, showing each answer at once.

        A group can take 30 seconds when the vacuum answers irregularly
        (issue #17), so the settings it never pushes come first in the list.
        """
        await asyncio.sleep(2)
        keys = self.profile.settings.live_control_keys
        for start in range(0, len(keys), _T16_LIVE_CHUNK):
            if self.stopping:
                return
            start_seq = self._prop_seq
            try:
                live = await self.api.read_properties(
                    self.device_id,
                    list(keys[start : start + _T16_LIVE_CHUNK]),
                    chunk_size=_T16_LIVE_CHUNK,
                    attempts=3,
                )
            except Exception as err:  # noqa: BLE001 - best effort, never fatal
                _LOGGER.debug("T16 awake refresh failed (non-fatal): %s", err)
                return
            if not live or self.stopping:
                continue
            new_keys = self._apply_h15_values(
                {f"{s}.{p}": value for (s, p), value in live.items()}, min_seq=start_seq
            )
            if new_keys and self.new_prop_callback:
                self.new_prop_callback(new_keys)
            self.async_set_updated_data(self._build_data())

    async def _async_h15_awake_refresh(self) -> None:
        start_seq = self._prop_seq
        await asyncio.sleep(2)
        try:
            live = await self._get_h15_targeted_live_props()
        except Exception as err:  # noqa: BLE001 - best effort, never fatal
            _LOGGER.debug("H15 awake refresh failed (non-fatal): %s", err)
            return
        if not live:
            return
        new_keys = self._apply_h15_values(live, min_seq=start_seq)
        if new_keys and self.new_prop_callback:
            self.new_prop_callback(new_keys)
        self.async_set_updated_data(self._build_data())
        _LOGGER.info("H15 awake refresh read %d live properties", len(live))

    @staticmethod
    def _property_sort_key(key: str) -> tuple[int, int]:
        try:
            siid, piid = key.split(".", 1)
            return int(siid), int(piid)
        except (TypeError, ValueError):
            return (9999, 9999)

    @staticmethod
    def _all_h15_scan_keys() -> list[str]:
        return [
            f"{siid}.{piid}"
            for siid in _H15_SCAN_SIIDS
            for piid in _H15_PIID_RANGE
            # Never ask for the serial number.
            if (siid, piid) != (1, 5)
        ]

    def _build_data(self) -> dict[str, Any]:
        """Flatten properties for Home Assistant entities."""
        data: dict[str, Any] = {
            f"{siid}.{piid}": value
            for (siid, piid), value in self.props.items()
        }

        # Never apply the inherited H14 status-group table to H15 / T16.
        if self.has_mix_layout:
            for key in ("2.1", "4.1", "4.2"):
                if type(data.get(key)) is not int or data[key] < 0:
                    data[key] = None
            activity = self.mix_status_table.get(data["2.1"])
            data["status_group"] = "charging" if activity == "charged" else activity
        elif not self._is_pro_heat:
            status = self.props.get((2, 1))
            if status is not None:
                try:
                    data["status_group"] = STATUS_GROUP.get(int(status), "unknown")
                except (TypeError, ValueError):
                    data["status_group"] = "unknown"

        return data

    async def _get_status_props_chunked(
        self,
        keys: list[str],
        *,
        chunk_size: int = _H15_DISCOVERY_CHUNK,
        dates: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read cloud-cached status properties in bounded chunks.

        The date the cloud saved each value is added to dates, when given.
        """
        result: dict[str, Any] = {}
        for start in range(0, len(keys), chunk_size):
            chunk = keys[start : start + chunk_size]
            try:
                if dates is None:
                    values = await self.api.get_status_props(self.device_id, chunk)
                else:
                    rows = await self.api.get_status_rows(self.device_id, chunk)
                    values = {key: value for key, (value, _date) in rows.items()}
                    dates.update({key: date for key, (_value, date) in rows.items()})
            except DreameAuthError:
                raise
            except (DreameAPIError, ValueError) as err:
                _LOGGER.debug("status_props chunk failed (non-fatal): %s", err)
                continue
            if isinstance(values, dict):
                result.update(values)
        return result

    async def _get_h15_targeted_live_props(self) -> dict[str, Any]:
        """Try direct read-only get_properties for app-known H15 / T16 keys.

        The cloud cache is the primary source on this model. Direct RPC often
        returns null while the unit sleeps, but it can expose extra settings
        while the vacuum is awake. Only successful, non-null results are merged.
        """
        result: dict[str, Any] = {}
        if self._is_t16:
            priority_keys = list(self.profile.settings.live_control_keys)
            probe_keys = (
                []
                if self._h15_discovery_done
                else [
                    k for k in H15_TARGETED_KEYS
                    if k not in LAST_CLEAN_KEYS.union(priority_keys)
                ]
            )
            if callable(getattr(self.api, "read_properties", None)):
                priority_vals = await self.api.read_properties(
                    self.device_id, priority_keys, chunk_size=8, attempts=3
                )
                probe_vals = (
                    await self.api.read_properties(
                        self.device_id, probe_keys, chunk_size=10, attempts=1
                    )
                    if probe_keys
                    else {}
                )
                merged = {**probe_vals, **priority_vals}
                return {f"{s}.{p}": v for (s, p), v in merged.items()}
            ordered_keys = [*priority_keys, *probe_keys]
            props = [{"siid": s, "piid": p} for s, p in ordered_keys]
            chunk_size = 8
        else:
            keys = [key for key in H15_TARGETED_KEYS if key not in LAST_CLEAN_KEYS]
            if callable(getattr(self.api, "read_properties", None)):
                # Settings first, in small requests and with retries: a vacuum may
                # leave most requests unanswered, and it does not push these.
                settings = self.profile.settings.control_keys
                # One try while it sleeps, and during the first scan, which holds
                # back the values of the cache until it ends.
                patient = self._h15_discovery_done and self.props.get((1, 28)) not in (7, "7")
                values = await self.api.read_properties(
                    self.device_id,
                    [key for key in keys if key in settings],
                    chunk_size=8,
                    attempts=3 if patient else 1,
                )
                result = {f"{s}.{p}": v for (s, p), v in values.items()}
                keys = [key for key in keys if key not in settings]
            props = [{"siid": s, "piid": p} for s, p in keys]
            chunk_size = _H15_DIRECT_CHUNK

        for start in range(0, len(props), chunk_size):
            chunk = props[start : start + chunk_size]
            try:
                rows = await self.api.get_properties(self.device_id, chunk)
            except DreameAuthError:
                raise
            except (DreameAPIError, ValueError) as err:
                _LOGGER.debug("H15 direct get_properties failed (non-fatal): %s", err)
                continue

            for item in rows or []:
                try:
                    if int(item.get("code", -1)) != 0:
                        continue
                    value = item.get("value")
                    if value is None:
                        continue
                    key = f"{int(item['siid'])}.{int(item['piid'])}"
                except (KeyError, TypeError, ValueError):
                    continue
                result[key] = value

        return result

    async def _read_full_h15_profile(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Read the expanded H15 profile: (cloud cache, answers of the device)."""
        cached = await self._get_status_props_chunked(self._all_h15_scan_keys())
        usable = {key: value for key, value in cached.items() if value is not None}
        return usable, await self._get_h15_targeted_live_props()

    def _apply_h15_scan(
        self, cached: dict[str, Any], live: dict[str, Any], start_seq: int
    ) -> set[tuple[int, int]]:
        """Merge a full read, preferring the device over the cloud cache."""
        new_keys = self._apply_h15_values(live, min_seq=start_seq)
        return new_keys | self._apply_h15_values(
            {key: value for key, value in cached.items() if key not in live},
            min_seq=start_seq,
            from_cache=True,
        )

    def _h15_is_setting(self, pair: tuple[int, int]) -> bool:
        """Return whether a key is a setting, not telemetry."""
        # The self-cleaning mode copies are written back with a drying mode,
        # even on models that do not expose them.
        return pair in {(1, 8), (1, 75), (1, 81)} or (
            pair in self.profile.settings.control_keys
        )

    def _h15_is_persisted(self, pair: tuple[int, int]) -> bool:
        # Writable settings only, so dropdowns, switches and schedule time stay
        # available across HA restarts while the vacuum is sleeping.
        tables = self.profile.settings
        return (
            tables is not None
            and pair in tables.control_keys
            and pair not in _H15_PERSIST_EXCLUDE
        )

    async def _async_restore_h15_settings(self) -> None:
        """Seed settings values cached from earlier sessions (live data wins)."""
        self._h15_settings_restored = True
        try:
            stored = await self._h15_settings_store.async_load() or {}
        except Exception as err:  # noqa: BLE001 - cache only, never fatal
            _LOGGER.debug("H15 settings cache could not be loaded: %s", err)
            return
        restored = 0
        for key, value in (stored.get("values") or {}).items():
            try:
                siid_text, piid_text = key.split(".", 1)
                pair = (int(siid_text), int(piid_text))
            except (AttributeError, TypeError, ValueError):
                continue
            if (
                value in (None, -1, "-1")
                or not self._h15_is_persisted(pair)
                or pair in self.props
            ):
                continue
            self.props[pair] = value
            self._trusted_keys.add(pair)
            self._known_at[pair] = datetime.now(UTC)
            restored += 1
        if restored:
            _LOGGER.debug("Restored %s cached H15 setting value(s)", restored)
        if self._is_h15:
            for pair, value in _H15_APP_DEFAULTS.items():
                if pair not in self.props:
                    self.props[pair] = value
                    self.h15_app_defaults.add(pair)

    @callback
    def _schedule_h15_extras(self) -> None:
        """Hourly read-only app data: cleaning record and firmware check."""
        now = datetime.now(UTC)
        if self._h15_extras_at and now - self._h15_extras_at < _H15_EXTRAS_INTERVAL:
            return
        if self._h15_extras_task and not self._h15_extras_task.done():
            return
        self._h15_extras_at = now
        self._h15_extras_task = self._start_background(
            self._async_refresh_h15_extras(), "dreame_h15_extras"
        )

    async def _async_refresh_h15_extras(self) -> None:
        # Home Assistant's own, already loaded time zone: building a ZoneInfo
        # here would read tzdata from disk inside the event loop.
        tz_name = str(self.hass.config.time_zone or "UTC")  # sent to the statistics API
        tz = dt_util.get_default_time_zone()
        now = datetime.now(tz)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        begin = today - timedelta(days=29)
        begin_ms, end_ms = int(begin.timestamp() * 1000), int(now.timestamp() * 1000)
        stats: dict[str, Any] = {}
        try:
            levels = {}
            for name, piid in (("light", 64), ("moderate", 65), ("heavy", 66)):
                rows = await self.api.get_clean_statistics(
                    self.device_id, piid, 1, begin_ms, end_ms, tz_name
                )
                for row in rows:
                    day = str(row.get("day") or "").split(" ")[0]
                    if not day:
                        continue
                    try:
                        seconds = int(float(row.get("data") or 0))
                    except (TypeError, ValueError):
                        seconds = 0
                    levels.setdefault(day, {"light": 0, "moderate": 0, "heavy": 0})[name] = seconds
            days = dict(sorted(levels.items()))
            today_key = today.strftime("%Y-%m-%d")
            week_keys = {(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)}
            def _sum(keys):
                out = {"light": 0, "moderate": 0, "heavy": 0}
                for k in keys:
                    for lvl, sec in days.get(k, {}).items():
                        out[lvl] += sec
                return out
            stats["today"] = _sum({today_key})
            stats["week"] = _sum(week_keys)
            stats["month"] = _sum(set(days))
            stats["daily"] = {k: sum(v.values()) for k, v in days.items()}
        except DreameAPIError as err:
            _LOGGER.debug("H15 cleaning statistics unavailable: %s", err)
        try:
            sessions = await self.api.get_clean_sessions(self.device_id, begin_ms, end_ms)
            parsed = []
            for item in sessions:
                try:
                    content = json.loads(item.get("valueStr") or "[]")
                except (TypeError, ValueError):
                    content = []
                if not isinstance(content, list):
                    content = []
                seconds = 0
                for c in content:
                    if isinstance(c, dict) and c.get("piid") in _H15_SESSION_DUR_PIIDS:
                        try:
                            seconds += int(c.get("value") or 0)
                        except (TypeError, ValueError):
                            continue
                try:
                    ts = datetime.fromtimestamp(int(item.get("eventTime")) / 1000, UTC)
                except (TypeError, ValueError, OverflowError, OSError):
                    continue
                parsed.append({"time": ts.isoformat(), "seconds": seconds})
            parsed.sort(key=lambda s: s["time"], reverse=True)
            stats["sessions"] = parsed[:20]
            week_start = (today - timedelta(days=6)).astimezone(UTC).isoformat()
            stats["sessions_week"] = sum(1 for s in parsed if s["time"] >= week_start)
            stats["sessions_month"] = len(parsed)
        except DreameAPIError as err:
            _LOGGER.debug("H15 cleaning sessions unavailable: %s", err)
        if stats:
            stats["updated"] = datetime.now(UTC).isoformat()
            self.h15_clean_stats = stats
        try:
            self.h15_firmware = await self.api.check_device_version(self.device_id)
        except DreameAPIError as err:
            _LOGGER.debug("H15 firmware check unavailable: %s", err)
        self.async_set_updated_data(self._build_data())

    @callback
    def _schedule_h15_settings_save(self) -> None:
        """Persist the latest known settings values (debounced)."""
        if self.profile.settings is None:
            return

        def _data() -> dict[str, Any]:
            return {
                "values": {
                    f"{siid}.{piid}": value
                    for (siid, piid), value in self.props.items()
                    if value not in (None, -1, "-1")
                    and self._h15_is_persisted((siid, piid))
                    # Restored values win over the cloud cache: only keep the
                    # ones the device reported or HA wrote.
                    and (siid, piid) in self._trusted_keys
                    and (siid, piid) not in self.h15_app_defaults
                }
            }

        self._h15_settings_store.async_delay_save(_data, _H15_SETTINGS_SAVE_DELAY)

    def _apply_h15_values(
        self,
        values: dict[str, Any],
        *,
        min_seq: int | None = None,
        from_cache: bool = False,
        authoritative: bool = False,
        newer: dict[tuple[int, int], datetime] | None = None,
    ) -> set[tuple[int, int]]:
        """Apply returned H15 values and return newly discovered property keys.

        newer: the cached settings more recent than the known value, with their
        date (see _newer_in_cache).
        """
        newer = newer or {}
        new_keys: set[tuple[int, int]] = set()
        now = datetime.now(UTC)
        if authoritative and values:
            self._prop_seq += 1

        for key, value in values.items():
            if value is None:
                continue
            try:
                siid_text, piid_text = key.split(".", 1)
                pair = (int(siid_text), int(piid_text))
            except (TypeError, ValueError):
                continue

            if min_seq is not None and self._prop_updated_seq.get(pair, 0) > min_seq:
                # A newer MQTT push or user command updated this property while
                # a slow multi-chunk scan was in flight; never clobber it.
                continue
            if (
                from_cache
                and self._is_t16
                and pair in {(1, 28), (2, 1)}
                and self.mqtt
                and self.mqtt.connected
                and pair in self._mqtt_state_at
                and now - self._mqtt_state_at[pair] < timedelta(minutes=2)
            ):
                # The iotstatus HTTP cache lags behind real-time MQTT transitions.
                continue
            if (
                from_cache
                and pair in self._trusted_keys
                and self._h15_is_setting(pair)
                and (pair not in newer or value in (-1, "-1"))
            ):
                # The cache can hold an older setting. Changes made in the app
                # arrive through MQTT, the direct reads, or a newer cached value.
                continue

            if pair not in self.props:
                new_keys.add(pair)
            self.props[pair] = value
            if authoritative:
                self._prop_updated_seq[pair] = self._prop_seq
            if pair in newer:
                self._known_at[pair] = newer[pair]
            elif not from_cache and value not in (-1, "-1"):
                self._trusted_keys.add(pair)
                self._known_at[pair] = now
            self.h15_app_defaults.discard(pair)

            if key not in self._h15_poll_keys:
                self._h15_poll_keys.append(key)

        self._h15_poll_keys.sort(key=self._property_sort_key)
        self._schedule_h15_settings_save()
        return new_keys

    def _newer_in_cache(self, dates: dict[str, Any]) -> dict[tuple[int, int], datetime]:
        """Return the settings the cloud updated after their value was received.

        The app and every direct read refresh the cache, so this catches a change
        made in the app that the vacuum did not push (issue #17). The date must
        also have moved since the previous poll: a clock that is off then cannot
        bring back an old value again and again.
        """
        newer: dict[tuple[int, int], datetime] = {}
        for key, raw in dates.items():
            date = parse_cache_date(raw)
            siid, _, piid = key.partition(".")
            if date is None or not (siid.isdecimal() and piid.isdecimal()):
                continue
            pair = (int(siid), int(piid))
            previous = self._cache_dates.get(pair)
            self._cache_dates[pair] = date
            known_at = self._known_at.get(pair)
            if (
                previous is not None
                and known_at is not None
                and date > previous
                and date > known_at + _CACHE_DATE_MARGIN
            ):
                newer[pair] = date
        return newer

    async def _async_discover_h15_properties(self) -> None:
        """Discover all readable properties in the expanded H15 profile."""
        if self._h15_discovery_done:
            return

        async with self._h15_discovery_lock:
            if self._h15_discovery_done:
                return

            start_seq = self._prop_seq
            cached, live = await self._read_full_h15_profile()
            new_keys = self._apply_h15_scan(cached, live, start_seq)
            self._h15_discovery_done = True

            if new_keys and self.new_prop_callback:
                self.new_prop_callback(new_keys)

            _LOGGER.info(
                "%s baseline discovered %d properties for model=%s "
                "(scan SIIDs 1-40 + 100, PIIDs 1-120)",
                self.profile.name,
                len({**cached, **live}),
                self._model,
            )

    async def _async_background_h15_discovery(self) -> None:
        """Run the full H15 discovery scan without blocking setup or polls."""
        try:
            await self._async_discover_h15_properties()
        except Exception as err:  # noqa: BLE001 - retried on the next poll
            _LOGGER.warning("H15 property discovery failed, will retry: %s", err)
            return
        self.async_set_updated_data(self._build_data())

    async def _async_poll_h15_properties(self, start_seq: int) -> None:
        """Refresh only properties already discovered for the H15 / T16.

        The cache never replaces a value received since start_seq, taken before
        the refresh asked the cloud anything.
        """
        if not self._h15_discovery_done:
            if self._is_t16:
                # Seed the 87 known targeted properties in one fast cloud call
                # so initial platform setup sees cached telemetry and -1 markers
                # immediately, and kick off the retried 8-key live read without
                # waiting behind the ~50-call full discovery scan.
                seed = await self._get_status_props_chunked(
                    [f"{s}.{p}" for s, p in H15_TARGETED_KEYS]
                )
                self._apply_h15_values(seed, min_seq=start_seq, from_cache=True)
                if self.snapshot.get("online") is not False:
                    self._schedule_h15_awake_refresh()
            # The full H15 scan is ~50 sequential cloud calls (~1 min). Running it
            # inside the first refresh made config-entry setup exceed its time
            # budget and get cancelled, so run it in the background instead.
            task = getattr(self, "_h15_discovery_task", None)
            if task is None or task.done():
                self._h15_discovery_task = self._start_background(
                    self._async_background_h15_discovery(), "dreame_h15_discovery"
                )
            return

        if not self._h15_poll_keys:
            return

        # The cache only gets a setting once someone has asked the vacuum for it,
        # often after the first scan: keep asking for all known keys. Not the arm:
        # its switches write the other bits back (see _H15_PERSIST_EXCLUDE).
        known = (
            [f"{s}.{p}" for s, p in self.profile.settings.live_control_keys]
            if self._is_t16
            else _H15_CACHE_KEYS
        )
        keys = list(dict.fromkeys((*self._h15_poll_keys, *known)))
        dates: dict[str, Any] | None = {} if self._is_t16 else None
        values = await self._get_status_props_chunked(keys, dates=dates)
        new_keys = self._apply_h15_values(
            values,
            min_seq=start_seq,
            from_cache=True,
            newer=self._newer_in_cache(dates or {}),
        )
        if new_keys and self.new_prop_callback:
            self.new_prop_callback(new_keys)
        # The cache rarely updates settings, so ask the device itself, even
        # when no MQTT push arrives (throttled in _schedule_h15_awake_refresh).
        if self.snapshot.get("online") is not False:
            self._schedule_h15_awake_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        """Refresh cloud snapshot and cached properties."""
        start_seq = self._prop_seq
        if self.has_mix_layout:
            self._mix_seen.clear()
        if self.profile.settings is not None and not self._h15_settings_restored:
            await self._async_restore_h15_settings()
        if self._is_pro_heat:
            self._schedule_h15_extras()
        try:
            # On the initial refresh right after setup, reuse the device record
            # already fetched in async_setup_entry instead of calling listV2 twice.
            if (
                not self._initial_record_used
                and self.device_info_raw.get("did") is not None
                and self.device_info_raw.get("model")
            ):
                self._initial_record_used = True
                snapshot = DreameAPI.snapshot_from_record(self.device_info_raw)
            else:
                self._initial_record_used = True
                snapshot = await self.api.get_device_snapshot(self.device_id)
        except DreameAuthError as err:
            raise ConfigEntryAuthFailed(
                f"Dreame credentials rejected: {err}"
            ) from err
        except DreameAPIError as err:
            self.cloud_available = False
            _LOGGER.warning("Dreame cloud poll failed: %s", err)
            if self.props and self.mqtt and self.mqtt.connected:
                return self._build_data()
            raise UpdateFailed(f"Dreame API error: {err}") from err

        self.cloud_available = True

        if snapshot:
            self.snapshot = snapshot
            if snapshot.get("battery") is not None and (3, 1) not in self.props:
                self.props[(3, 1)] = snapshot["battery"]
            if snapshot.get("status") is not None and (2, 1) not in self.props:
                self.props[(2, 1)] = snapshot["status"]
            if self.mqtt and self.api.access_token:
                self.mqtt.update_token(self.api.access_token)

        try:
            if self._is_pro_heat:
                await self._async_poll_h15_properties(start_seq)
            elif self.has_mix_layout:
                poll_keys = (
                    _H15_FOAMWASH_POLL_KEYS if self.is_h15_foamwash else _H15_MIX_POLL_KEYS
                )
                values = await self.api.get_status_props(self.device_id, list(poll_keys))
                # Some responses only include activity in the device snapshot.
                # Prefer the property and any live push received during this poll.
                if snapshot:
                    values = {"2.1": snapshot.get("status"), "3.1": snapshot.get("battery"), **values}
                reported = {
                    pair: values[key]
                    for key, pair in poll_keys.items()
                    # A value pushed, or read from the vacuum, during this poll
                    # is newer.
                    if values.get(key) is not None
                    and pair not in self._mix_seen
                    and self._prop_updated_seq.get(pair, 0) <= start_seq
                }
                reported = self._drop_unchanged_clean(reported)
                for pair, value in reported.items():
                    # The cache can keep an old setting: once the vacuum has
                    # pushed the real value, only another push replaces it.
                    if (
                        self.is_h15_foamwash
                        and pair in self._trusted_keys
                        and self._h15_is_setting(pair)
                    ):
                        continue
                    self.props[pair] = value
                    self._mix_seen.add(pair)
                if self.is_h15_foamwash and self.snapshot.get("online") is not False:
                    self._schedule_foamwash_settings_read()
            else:
                values = await self.api.get_status_props(self.device_id, _POLL_KEYS)
                for key, value in values.items():
                    if value is None:
                        continue
                    try:
                        siid_text, piid_text = key.split(".", 1)
                        pair = (int(siid_text), int(piid_text))
                    except (AttributeError, TypeError, ValueError):
                        continue
                    # The cache often holds a stale setting (the last command
                    # sent, not a change made in the app): once the device or
                    # an HA write gave the real value, keep it. Changes made
                    # elsewhere arrive through the direct read and MQTT.
                    if pair in H14_LIVE_KEYS and pair in self._trusted_keys:
                        continue
                    self.props[pair] = value
                # Settings are not in the cloud cache: ask the device itself,
                # in the background (see _schedule_h14_live_read). Skipped
                # while the cloud says it is offline (it would only time out)
                # and never sent for the read-only generic profile.
                if not self.is_generic and self.snapshot.get("online") is not False:
                    self._schedule_h14_live_read()
        except DreameAuthError as err:
            raise ConfigEntryAuthFailed(
                f"Dreame credentials rejected: {err}"
            ) from err
        except (DreameAPIError, ValueError) as err:
            _LOGGER.debug("status_props poll failed (non-fatal): %s", err)

        return self._build_data()
