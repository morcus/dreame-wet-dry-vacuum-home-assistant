"""Time platform for Dreame wet & dry vacuum (writable time-of-day properties)."""
from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DreameWetDryConfigEntry
from .const import KNOWN_TIME_PROPS, decode_h14_dry_schedule
from .entity import DreameWetDryEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DreameWetDryConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up time entities."""
    coordinator = entry.runtime_data
    if not coordinator.profile.writable or coordinator.is_h15_pro_heat:
        return

    async_add_entities(
        DreameWetDryTime(coordinator, key, meta)
        for key, meta in KNOWN_TIME_PROPS.items()
    )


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
