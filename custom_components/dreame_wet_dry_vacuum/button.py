"""Button platform for Dreame wet & dry vacuum."""
from __future__ import annotations

import asyncio

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DreameWetDryConfigEntry
from .api import DreameAPIError
from .const import (
    DIRTY_TANK_FULL,
    DOMAIN,
    H15_BUTTON_COMMANDS,
    H15_FOAMWASH_BUTTON_TRANSLATION_KEYS,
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

    if coordinator.is_h15_mix:
        async_add_entities([DreameH15MixSelfCleanButton(coordinator)])
        return

    if coordinator.is_h15_foamwash or coordinator.is_h15_pro:
        async_add_entities(
            DreameWetDryCommandButton(coordinator, command, H15_BUTTON_COMMANDS[command])
            for command in H15_FOAMWASH_BUTTON_TRANSLATION_KEYS
        )
        return

    if coordinator.is_pro_heat:
        def _t16_button_supported(command: str, meta: dict) -> bool:
            if not coordinator.is_t16:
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


class DreameH15MixSelfCleanButton(DreameWetDryEntity, ButtonEntity):
    """Confirm sustained activity since a full tank can pause a cycle just after start."""

    def __init__(self, coordinator: DreameWetDryCoordinator) -> None:
        super().__init__(coordinator, (1, 1), KNOWN_BUTTON_PROPS[(1, 1)])
        self._starting = False

    def _block_reason(self) -> str | None:
        coordinator = self.coordinator
        error = coordinator.data.get("4.2")
        if error is not None and error & DIRTY_TANK_FULL["bit_mask"]:
            return "h15_mix_tank_full"
        if coordinator.data.get("status_group") == "self_cleaning_paused":
            return "h15_mix_paused"
        if (
            not super().available
            or not coordinator.cloud_available
            or coordinator.stopping
            or coordinator.snapshot.get("online") is not True
            or error is None
        ):
            return "h15_mix_not_ready"
        return None

    @property
    def available(self) -> bool:
        return (
            self._block_reason() is None
            and self.coordinator.data.get("status_group") == "charging"
        )

    async def async_press(self) -> None:
        coordinator = self.coordinator
        if self._starting or not self.available:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=self._block_reason() or "h15_mix_not_ready",
            )
        self._starting = True
        try:
            # The regular poll can be five minutes old if MQTT disconnected.
            await coordinator.async_refresh()
            if not self.available or not coordinator.mix_state_fresh:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key=self._block_reason() or "h15_mix_not_ready",
                )
            # Do not optimistically write 1.1 to telemetry. Even MIoT code 1
            # only acknowledges the request, not the start of the cycle.
            if not await coordinator.api.set_property(coordinator.device_id, 1, 1, 1):
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="h15_mix_rejected"
                )
            active = 0
            for _ in range(5):
                await asyncio.sleep(2)
                # A live MQTT fault can arrive before the cloud cache catches up.
                if reason := self._block_reason():
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key=reason)
                await coordinator.async_refresh()
                if reason := self._block_reason():
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key=reason)
                status = coordinator.data.get("status_group")
                if coordinator.mix_state_fresh and status in {
                    "self_cleaning", "hot_water_self_cleaning"
                }:
                    active += 1
                    if active == 2:
                        return
                else:
                    active = 0
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="h15_mix_unconfirmed"
            )
        except DreameAPIError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="h15_mix_unconfirmed"
            ) from err
        finally:
            self._starting = False


class DreameWetDryCommandButton(CoordinatorEntity[DreameWetDryCoordinator], ButtonEntity):
    """A model-specific operation, not a writable telemetry property."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, command: str, meta: dict) -> None:
        super().__init__(coordinator)
        self._command = command
        if coordinator.is_h15_foamwash or coordinator.is_h15_pro:
            self._attr_translation_key = H15_FOAMWASH_BUTTON_TRANSLATION_KEYS[command]
        elif (
            coordinator.is_t16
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
