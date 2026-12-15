"""Select platform for Dreame wet & dry vacuum (writable enum properties)."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DreameWetDryConfigEntry
from .const import (
    H15_PRIMARY_SELECT_KEYS,
    H15_SELECT_SETTINGS,
    H15_SELECT_VALUE_ALIASES,
    KNOWN_SELECT_PROPS,
    T16_PRIMARY_SELECT_KEYS,
    T16_SELECT_OPTIONS,
    T16_SELECT_SETTINGS,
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
    if coordinator.is_pro_heat:
        select_table = (
            T16_SELECT_SETTINGS
            if coordinator.is_t16_pro_heat
            else H15_SELECT_SETTINGS
        )
        primary_keys = (
            T16_PRIMARY_SELECT_KEYS
            if coordinator.is_t16_pro_heat
            else H15_PRIMARY_SELECT_KEYS
        )
        async_add_entities(
            DreameH15Select(coordinator, key)
            for key in select_table
            if key in primary_keys
            and not (
                coordinator.is_t16_pro_heat
                and coordinator.props.get(key) in (-1, "-1")
            )
        )
        return

    async_add_entities(
        DreameWetDrySelect(coordinator, key, meta)
        for key, meta in KNOWN_SELECT_PROPS.items()
    )


class DreameWetDrySelect(DreameWetDryEntity, SelectEntity):
    """An enum device setting exposed as a dropdown.

    Options are translation keys; labels come from the "state" section of
    entity.select.<key> in translations/<lang>.json.
    """

    def __init__(self, coordinator, key, meta) -> None:
        super().__init__(coordinator, key, meta)
        self._value_to_option: dict[int, str] = meta["options"]
        self._read_aliases: dict[int, int] = meta.get("read_aliases", {})
        self._option_to_value = {v: k for k, v in self._value_to_option.items()}
        self._attr_options = list(self._value_to_option.values())

    @property
    def current_option(self) -> str | None:
        raw = self._raw
        if raw is None:
            return None
        try:
            ival = int(raw)
        except (ValueError, TypeError):
            return None
        return self._value_to_option.get(self._read_aliases.get(ival, ival))

    async def async_select_option(self, option: str) -> None:
        value = self._option_to_value.get(option)
        if value is not None:
            await self._set(value)


class DreameH15Select(DreameH15Setting, SelectEntity):
    """An H15 enum shown as a dropdown with only app-supported options."""

    def __init__(self, coordinator, key) -> None:
        super().__init__(coordinator, key)
        is_t16 = bool(getattr(coordinator, "is_t16_pro_heat", False))
        self._custom_weekdays_option = (
            "custom_weekdays" if is_t16 and key in T16_SELECT_OPTIONS else "Custom weekdays"
        )
        if is_t16 and key in T16_SELECT_OPTIONS:
            self._options = T16_SELECT_OPTIONS[key]
        elif is_t16:
            self._options = T16_SELECT_SETTINGS[key]
        else:
            self._options = H15_SELECT_SETTINGS[key]
        self._attr_options = list(self._options.values())

    @property
    def current_option(self) -> str | None:
        if self._key == (1, 77) and self._raw not in self._options:
            try:
                decode_schedule(self._raw)
                return self._custom_weekdays_option
            except ValueError:
                return None
        raw = self._raw
        if self._key == (24, 1):
            raw = raw & 29 if raw is not None and raw <= 31 else None
        raw = H15_SELECT_VALUE_ALIASES.get(self._key, {}).get(raw, raw)
        return self._options.get(raw)

    @property
    def available(self) -> bool:
        if self._key == (24, 1):
            return super().available and self._raw is not None and self._raw <= 31
        return super().available

    @property
    def options(self) -> list[str]:
        options = list(self._options.values())
        if self.current_option == self._custom_weekdays_option:
            options.append(self._custom_weekdays_option)
        return options

    async def async_select_option(self, option: str) -> None:
        if (
            option == self._custom_weekdays_option
            and self.current_option == self._custom_weekdays_option
        ):
            return
        for raw, label in self._options.items():
            if option == label:
                await self._write(raw)
                return
        raise HomeAssistantError(f"Unsupported H15 option: {option}")
