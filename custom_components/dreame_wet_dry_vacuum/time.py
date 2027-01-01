"""Time platform for Dreame wet & dry vacuum (writable time-of-day properties)."""
from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DreameWetDryConfigEntry
from .const import H15_NUMBER_SETTINGS, KNOWN_TIME_PROPS, decode_h14_dry_schedule
from .entity import DreameH15Setting, DreameWetDryEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DreameWetDryConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up time entities."""
    coordinator = entry.runtime_data
    if not coordinator.profile.writable:
        return
    if coordinator.is_pro_heat_translated or coordinator.is_h15_foamwash:
        if coordinator.props.get((1, 76)) not in (-1, "-1"):
            async_add_entities([DreameH15ScheduleTime(coordinator)])
        return
    if coordinator.is_pro_heat:
        return

    async_add_entities(
        DreameWetDryTime(coordinator, key, meta)
        for key, meta in KNOWN_TIME_PROPS.items()
    )


class DreameH15ScheduleTime(DreameH15Setting, TimeEntity):
    """Native HH:MM clock picker for the wash & dry schedule (1.76), except on the H15 Pro Heat."""

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, (1, 76))
        self._attr_icon = "mdi:clock-time-four-outline"

    @property
    def native_value(self) -> time | None:
        value = self._raw
        minimum, maximum, step = H15_NUMBER_SETTINGS[(1, 76)]
        if value is None or not minimum <= value <= maximum or value % step != 0:
            return None
        return time(value // 3600, (value % 3600) // 60)

    async def async_set_value(self, value: time) -> None:
        await self._write(value.hour * 3600 + value.minute * 60)


class DreameWetDryTime(DreameWetDryEntity, TimeEntity):
    """A time-of-day device setting stored as seconds since midnight."""

    @property
    def native_value(self) -> time | None:
        raw = self._raw
        if raw is None or isinstance(raw, bool):
            return None
        try:
            seconds = int(raw)
        except (TypeError, ValueError):
            return None
        if not 0 <= seconds <= 86399:
            return None
        return time(seconds // 3600, (seconds % 3600) // 60)

    async def async_set_value(self, value: time) -> None:
        await self._set(value.hour * 3600 + value.minute * 60)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        enabled, days = decode_h14_dry_schedule(self.coordinator.data.get("1.13"))
        return {
            "schedule_enabled": enabled,
            "schedule_days": days,
        }
