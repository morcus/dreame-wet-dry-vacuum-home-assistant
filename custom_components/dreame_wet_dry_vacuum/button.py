"""Button platform for Dreame wet & dry vacuum."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DreameWetDryConfigEntry
from .api import DreameAPIError
from .const import (
    H15_BUTTON_COMMANDS,
    KNOWN_BUTTON_PROPS,
    T16_BUTTON_TRANSLATION_KEYS,
    build_h15_command_plan,
)
from .coordinator import DreameWetDryCoordinator
from .entity import DreameWetDryEntity, build_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DreameWetDryConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if not coordinator.profile.writable:
        return

    if coordinator.is_pro_heat:
        def _t16_button_supported(command: str, meta: dict) -> bool:
            if not coordinator.is_t16_pro_heat:
                return True
            if command == "resume_self_clean":
                return True
            if "reset" not in meta:
                return False
            if command == "reset_back_brush":
                return coordinator.props.get((7, 7)) not in (None, -1, "-1")
            return True

        async_add_entities(
            DreameWetDryCommandButton(coordinator, command, meta)
            for command, meta in H15_BUTTON_COMMANDS.items()
            if _t16_button_supported(command, meta)
        )
        return

    async_add_entities(
        DreameWetDryButton(coordinator, key, meta)
        for key, meta in KNOWN_BUTTON_PROPS.items()
    )


class DreameWetDryButton(DreameWetDryEntity, ButtonEntity):
    """Send a fixed value to a property when pressed."""

    def __init__(self, coordinator, key, meta) -> None:
        super().__init__(coordinator, key, meta)
        self._press_value = meta.get("press_value", 1)

    async def async_press(self) -> None:
        await self._set(self._press_value)


class DreameWetDryCommandButton(CoordinatorEntity[DreameWetDryCoordinator], ButtonEntity):
    """A model-specific operation, not a writable telemetry property."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, command: str, meta: dict) -> None:
        super().__init__(coordinator)
        self._command = command
        if (
            getattr(coordinator, "is_t16_pro_heat", False)
            and command in T16_BUTTON_TRANSLATION_KEYS
        ):
            self._attr_translation_key = T16_BUTTON_TRANSLATION_KEYS[command]
        else:
            self._attr_name = meta["name"]
        self._attr_icon = meta["icon"]
        self._attr_unique_id = f"{coordinator.device_id}_h15_command_{command}"
        self._attr_device_info = build_device_info(coordinator)
        if "reset" in meta:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if meta.get("optional"):
            self._attr_entity_registry_enabled_default = False

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        meta = H15_BUTTON_COMMANDS[self._command]
        snap = self.coordinator.snapshot or self.coordinator.device_info_raw
        if "move" in meta and snap.get("online") is not True:
            return False
        try:
            build_h15_command_plan(
                self._command,
                self.coordinator.props,
                profile_key=self.coordinator.profile.key,
            )
        except ValueError:
            return False
        return True

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_send_h15_command(self._command)
        except (ValueError, DreameAPIError) as err:
            raise HomeAssistantError(str(err)) from err
