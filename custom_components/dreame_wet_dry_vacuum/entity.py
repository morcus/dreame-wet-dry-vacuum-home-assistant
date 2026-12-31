"""Shared base entity for Dreame wet & dry vacuum controls."""
from __future__ import annotations

from typing import Any

from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import DreameAPIError
from .const import (
    DOMAIN,
    H14_LIVE_KEYS,
    H15_PROPERTY_META,
    MANUFACTURER,
    MODEL,
    h15_hot_water_or_off,
    h15_setting_name,
)
from .coordinator import DreameWetDryCoordinator


def build_device_info(coordinator: DreameWetDryCoordinator) -> DeviceInfo:
    """Device registry info shared by every entity of this device.

    The device-list record has no top-level "name"; the display name lives in
    deviceInfo.displayName (or customName).
    """
    snap = coordinator.device_info_raw
    return DeviceInfo(
        identifiers={(DOMAIN, str(coordinator.device_id))},
        name=(snap.get("deviceInfo") or {}).get("displayName")
        or snap.get("customName")
        or snap.get("name")
        or "Dreame Wet & Dry Vacuum",
        manufacturer=MANUFACTURER,
        model=snap.get("model", MODEL),
        sw_version=snap.get("ver") or snap.get("firmware"),
    )


class DreameWetDryEntity(CoordinatorEntity[DreameWetDryCoordinator]):
    """Base entity bound to one (siid, piid) property."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DreameWetDryCoordinator, key: tuple[int, int], meta: dict) -> None:
        super().__init__(coordinator)
        self._key = key
        self._siid, self._piid = key
        self._data_key = f"{key[0]}.{key[1]}"
        self._meta = meta
        self._attr_unique_id = f"{coordinator.device_id}_{meta['key']}"
        # Display names come from translations/<lang>.json (entity section),
        # keyed by the meta "key"; the "name" field in const.py is documentation.
        self._attr_translation_key = meta["key"]
        self._attr_icon = meta.get("icon")
        if meta.get("config"):
            self._attr_entity_category = EntityCategory.CONFIG
        # Optimistic settings are read back from the device (H14_LIVE_KEYS),
        # so their state is real, not assumed.
        if meta.get("optimistic") and key not in H14_LIVE_KEYS:
            self._attr_assumed_state = True
        self._attr_device_info = build_device_info(coordinator)

    @property
    def _raw(self) -> Any:
        return self.coordinator.data.get(self._data_key)

    async def _set(self, value: Any) -> bool:
        """Write the property; surface a rejection in the UI, not only the log."""
        try:
            ok = await self.coordinator.async_set_prop(self._siid, self._piid, value)
        except DreameAPIError as err:
            raise HomeAssistantError(f"Dreame command failed: {err}") from err
        if not ok:
            raise HomeAssistantError(f"Dreame rejected the command for {self._data_key}")
        return True


class DreameH15Setting(CoordinatorEntity[DreameWetDryCoordinator]):
    """A model-specific setting with explicit write error handling."""

    _attr_has_entity_name = True
    # Daily controls belong in the device's Controls card, not Configuration.
    _attr_entity_category = None

    def __init__(self, coordinator, key: tuple[int, int], *, arm_bit: int | None = None) -> None:
        super().__init__(coordinator)
        self._key = key
        self._arm_bit = arm_bit
        suffix = f"_bit_{arm_bit}" if arm_bit is not None else ""
        self._attr_unique_id = f"{coordinator.device_id}_h15_setting_{key[0]}_{key[1]}{suffix}"
        tables = coordinator.profile.settings
        if arm_bit is None and key in tables.translation_keys:
            self._attr_translation_key = tables.translation_keys[key]
        elif arm_bit is not None and coordinator.is_h15_foamwash:
            self._attr_translation_key = f"lifting_arm_{tables.arm_modes[arm_bit]}"
        else:
            self._attr_name = (
                f"Lifting arm — {tables.arm_modes[arm_bit]}"
                if arm_bit is not None
                else h15_setting_name(key)
            )
        self._attr_icon = H15_PROPERTY_META[key].get("icon")
        self._attr_device_info = build_device_info(coordinator)

    @property
    def _raw(self) -> int | None:
        raw = self.coordinator.data.get(f"{self._key[0]}.{self._key[1]}")
        if isinstance(raw, bool):
            return None
        try:
            value = int(raw)
            return value if value >= 0 and value == float(raw) else None
        except (TypeError, ValueError, OverflowError):
            return None

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        is_t16 = self.coordinator.is_t16
        raw_val = self.coordinator.data.get(f"{self._key[0]}.{self._key[1]}")
        if is_t16 and raw_val in (-1, "-1"):
            return False
        if self._arm_bit is not None:
            return self._raw is not None and self._raw <= 31
        if self._key in {(16, 7), (16, 8), (16, 1), (16, 2)}:
            if is_t16:
                return True
            if self.coordinator.data.get("16.6") not in (1, "1"):
                return False
            if self._key in {(16, 1), (16, 2)} and self.coordinator.data.get("16.7") not in (4, "4"):
                return False
            if (
                self._key == (16, 1)
                and (16, 8) in self.coordinator.profile.settings.select_settings
            ):
                hot_water = h15_hot_water_or_off(self.coordinator.data.get("16.8"))
                return hot_water in (0, "0")
        return True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        write_source = f"Dreamehome {self.coordinator.profile.settings.name} app"
        return {
            "property": f"{self._key[0]}.{self._key[1]}",
            "raw_value": self._raw,
            "mapping_status": H15_PROPERTY_META[self._key]["confidence"],
            "write_source": write_source,
            **({"value_source": "app default (device has not reported it)"}
               if self._key in getattr(self.coordinator, "h15_app_defaults", ()) else {}),
        }

    async def _write(self, value: int) -> None:
        try:
            await self.coordinator.async_set_h15_setting(self._key, value, arm_bit=self._arm_bit)
        except (ValueError, DreameAPIError) as err:
            raise HomeAssistantError(str(err)) from err
