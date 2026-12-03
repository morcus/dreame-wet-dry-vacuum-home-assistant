"""Switch platform for Dreame wet & dry vacuum (writable boolean properties)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DreameWetDryConfigEntry
from .api import DreameAPIError
from .const import (
    H15_ARM_MODES,
    H15_SCHEDULE_DAYS,
    H15_SWITCH_SETTINGS,
    KNOWN_SWITCH_PROPS,
    decode_schedule,
)
from .entity import DreameH15Setting, DreameWetDryEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DreameWetDryConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if not coordinator.profile.writable:
        return
    if coordinator.is_h15_pro_heat:
        async_add_entities([
            *(DreameH15Switch(coordinator, key) for key in H15_SWITCH_SETTINGS),
            *(DreameH15Switch(coordinator, (24, 1), arm_bit=bit) for bit in H15_ARM_MODES),
            *(DreameWetDryScheduleDaySwitch(coordinator, day) for day in H15_SCHEDULE_DAYS),
        ])
        return

    async_add_entities(
        DreameWetDrySwitch(coordinator, key, meta)
        for key, meta in KNOWN_SWITCH_PROPS.items()
    )


class DreameWetDrySwitch(DreameWetDryEntity, SwitchEntity):
    """A boolean device setting (0/1, or 1/0 when the meta says "inverted").

    Settings missing from the cloud cache are read back from the device on
    every poll (H14_LIVE_KEYS); after a write the new value is shown at once.
    """

    @property
    def _on_value(self) -> int:
        return 0 if self._meta.get("inverted") else 1

    @property
    def is_on(self) -> bool | None:
        raw = self._raw
        if raw is None:
            return None
        try:
            return int(raw) == self._on_value
        except (ValueError, TypeError):
            return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(self._on_value)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(1 - self._on_value)


class DreameH15Switch(DreameH15Setting, SwitchEntity):
    """A boolean setting or one inverted lifting-arm mode bit."""

    @property
    def is_on(self) -> bool | None:
        value = self._raw
        if value is None:
            return None
        if self._arm_bit is not None:
            return value <= 31 and not bool(value & (1 << self._arm_bit))
        on, off = H15_SWITCH_SETTINGS[self._key]
        return True if value == on else False if value == off else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._write(1 if self._arm_bit is not None else H15_SWITCH_SETTINGS[self._key][0])

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._write(0 if self._arm_bit is not None else H15_SWITCH_SETTINGS[self._key][1])




class DreameWetDryScheduleDaySwitch(DreameH15Setting, SwitchEntity):
    """One scheduled weekday, preserving all other weekdays and start time."""

    def __init__(self, coordinator, day: int) -> None:
        super().__init__(coordinator, (1, 77))
        self._day = day
        self._attr_name = f"Wash and dry schedule — {H15_SCHEDULE_DAYS[day]}"
        self._attr_unique_id += f"_day_{day}"

    @property
    def is_on(self) -> bool | None:
        try:
            return self._day in decode_schedule(self._raw)["days"]
        except ValueError:
            return None

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    async def _set_day(self, enabled: bool) -> None:
        try:
            await self.coordinator.async_set_h15_schedule_day(self._day, enabled)
        except (ValueError, DreameAPIError) as err:
            raise HomeAssistantError(str(err)) from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_day(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_day(False)
