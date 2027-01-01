"""Switch platform for Dreame wet & dry vacuum (writable boolean properties)."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DreameWetDryConfigEntry
from .api import DreameAPIError
from .const import (
    DOMAIN,
    H15_DRY_STATES,
    H15_SCHEDULE_DAYS,
    H15_WASH_PAUSED_STATES,
    H15_WASH_STATES,
    KNOWN_SWITCH_PROPS,
    decode_schedule,
)
from .coordinator import DreameWetDryCoordinator
from .entity import DreameH15Setting, DreameWetDryEntity, build_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DreameWetDryConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if not coordinator.profile.writable:
        return
    if coordinator.is_h15_foamwash:
        tables = coordinator.profile.settings
        async_add_entities([
            *(DreameH15Switch(coordinator, key) for key in tables.switch_settings),
            *(DreameH15Switch(coordinator, (24, 1), arm_bit=bit) for bit in tables.arm_modes),
            *(DreameWetDryScheduleDaySwitch(coordinator, day) for day in H15_SCHEDULE_DAYS),
        ])
        return
    if coordinator.is_pro_heat:
        switch_settings = coordinator.profile.settings.switch_settings

        def _supported(key: tuple[int, int]) -> bool:
            return not (
                coordinator.is_t16
                and coordinator.props.get(key) in (-1, "-1")
            )

        async_add_entities([
            *(
                (
                    DreameT16TaskSwitch(
                        coordinator, "self_clean", "mdi:water-sync"
                    ),
                    DreameT16TaskSwitch(
                        coordinator, "drying", "mdi:hair-dryer"
                    ),
                )
                if coordinator.is_t16
                else ()
            ),
            *(
                DreameH15Switch(coordinator, key)
                for key in switch_settings
                if _supported(key)
            ),
            *(
                DreameH15Switch(coordinator, (24, 1), arm_bit=bit)
                for bit in coordinator.profile.settings.arm_modes
                if not coordinator.is_t16
            ),
            *(
                DreameWetDryScheduleDaySwitch(coordinator, day)
                for day in H15_SCHEDULE_DAYS
                if _supported((1, 77))
            ),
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
    def _switch_table(self) -> dict[tuple[int, int], tuple[int, int]]:
        return self.coordinator.profile.settings.switch_settings

    @property
    def is_on(self) -> bool | None:
        value = self._raw
        if value is None:
            return None
        if self._arm_bit is not None:
            return value <= 31 and not bool(value & (1 << self._arm_bit))
        on, off = self._switch_table[self._key]
        return True if value == on else False if value == off else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._write(1 if self._arm_bit is not None else self._switch_table[self._key][0])

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._write(0 if self._arm_bit is not None else self._switch_table[self._key][1])


class DreameWetDryScheduleDaySwitch(DreameH15Setting, SwitchEntity):
    """One scheduled weekday, preserving all other weekdays and start time."""

    def __init__(self, coordinator, day: int) -> None:
        super().__init__(coordinator, (1, 77))
        self._day = day
        if coordinator.is_pro_heat_translated or coordinator.is_h15_foamwash:
            self.__dict__.pop("_attr_name", None)
            self._attr_translation_key = f"t16_schedule_day_{day}"
        else:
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


class DreameT16TaskSwitch(
    CoordinatorEntity[DreameWetDryCoordinator], SwitchEntity
):
    """Operational switch for T16 self-cleaning or drying (on while active or paused)."""

    _attr_has_entity_name = True
    _OPTIMISTIC_WINDOW_S = 15.0

    def __init__(
        self,
        coordinator: DreameWetDryCoordinator,
        task: str,
        icon: str,
    ) -> None:
        super().__init__(coordinator)
        self._task = task
        self._attr_icon = icon
        slug = "self_cleaning" if task == "self_clean" else "drying"
        self._attr_translation_key = f"t16_{slug}"
        self._attr_unique_id = f"{coordinator.device_id}_t16_{slug}"
        self._attr_device_info = build_device_info(coordinator)
        self._optimistic: tuple[bool, float] | None = None
        self._optimistic_timer: asyncio.TimerHandle | None = None

    def _work_state(self) -> int | None:
        raw = self.coordinator.data.get("1.28")
        if isinstance(raw, bool):
            return None
        try:
            value = int(raw)
            return value if value >= 0 and value == float(raw) else None
        except (TypeError, ValueError, OverflowError):
            return None

    def _cancel_optimistic(self) -> None:
        if self._optimistic_timer is not None:
            self._optimistic_timer.cancel()
            self._optimistic_timer = None
        self._optimistic = None

    def _expire_optimistic(self) -> None:
        self._optimistic_timer = None
        if self._optimistic is not None:
            self._optimistic = None
            self._write_state()

    def _write_state(self) -> None:
        if getattr(self, "hass", None) is not None and hasattr(
            self, "async_write_ha_state"
        ):
            self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_optimistic()
        if hasattr(super(), "async_will_remove_from_hass"):
            await super().async_will_remove_from_hass()

    @property
    def _paused_states(self) -> set[int]:
        return H15_WASH_PAUSED_STATES if self._task == "self_clean" else {12}

    @property
    def _running_states(self) -> set[int]:
        return (
            H15_WASH_STATES | H15_WASH_PAUSED_STATES
            if self._task == "self_clean"
            else H15_DRY_STATES
        )

    @property
    def is_on(self) -> bool | None:
        state = self._work_state()
        if state is None:
            return None
        actual = state in self._running_states
        if self._optimistic is not None:
            target, expires_at = self._optimistic
            if actual == target:
                self._cancel_optimistic()
                return actual
            if time.monotonic() < expires_at:
                return target
            self._cancel_optimistic()
        return actual

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self._work_state()
        return {
            "work_state_raw": state,
            "paused": state in self._paused_states if state is not None else False,
        }

    async def _set_task(self, enabled: bool) -> None:
        try:
            sent = await self.coordinator.async_set_t16_task(self._task, enabled)
        except (ValueError, DreameAPIError) as err:
            raise HomeAssistantError(str(err)) from err
        if (
            sent is None
            and self._optimistic is not None
            and self._optimistic[0] != enabled
            and time.monotonic() < self._optimistic[1]
        ):
            # The vacuum has not reported the previous command yet, so nothing
            # was sent for this one: say so rather than lose it. The optimistic
            # state stays until the vacuum answers or its timer ends.
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="t16_task_stopping" if enabled else "t16_task_starting",
            )
        self._cancel_optimistic()
        post_state = self._work_state()
        actual = (
            post_state in self._running_states if post_state is not None else None
        )
        if sent is not None and actual != enabled:
            self._optimistic = (
                enabled,
                time.monotonic() + self._OPTIMISTIC_WINDOW_S,
            )
            self._optimistic_timer = asyncio.get_running_loop().call_later(
                self._OPTIMISTIC_WINDOW_S, self._expire_optimistic
            )
        # Also without a new optimistic state: the previous one may be shown.
        self._write_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_task(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_task(False)
