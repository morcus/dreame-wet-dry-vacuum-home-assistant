"""Binary sensor platform for Dreame wet & dry vacuum."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DreameWetDryConfigEntry
from .const import (
    ALERT_BINARY_SENSORS,
    DIRTY_TANK_FULL,
    H15_ALERT_BINARY_SENSORS,
    H15_FOAMWASH_BINARY_PROPS,
    H15_PRIMARY_ALERT_KEYS,
    KNOWN_BINARY_PROPS,
    T16_ALERT_TRANSLATION_KEYS,
)
from .coordinator import DreameWetDryCoordinator
from .entity import build_device_info

_BINARY_DEVICE_CLASSES = {
    "running": BinarySensorDeviceClass.RUNNING,
    "connectivity": BinarySensorDeviceClass.CONNECTIVITY,
    "problem": BinarySensorDeviceClass.PROBLEM,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DreameWetDryConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DreameWetDryCoordinator = entry.runtime_data

    if coordinator.is_pro_heat:
        # Use the Pro Heat app warning table; keep legacy H14 masks separate.
        # On T16 Pro Heat, merge 4.1 bit 0 + 4.2 bit 23 into a single
        # "Clean water tank empty" entity instead of creating a _2 duplicate.
        alert_keys = (
            H15_PRIMARY_ALERT_KEYS - {"h15_error_23_1"}
            if coordinator.is_t16
            else H15_PRIMARY_ALERT_KEYS
        )
        async_add_entities([
            DreameWetDryOnlineSensor(coordinator),
            DreameWetDryChargingSensor(coordinator),
            *(
                DreameWetDryMappedAlert(coordinator, meta)
                for meta in H15_ALERT_BINARY_SENSORS
                if meta["key"] in alert_keys
            ),
        ])
        return

    if coordinator.is_generic or coordinator.has_mix_layout:
        entities = [
            DreameWetDryOnlineSensor(coordinator),
            DreameWetDryChargingSensor(coordinator),
        ]
        if coordinator.is_h15_mix:
            entities.append(DreameWetDryAlertBinary(coordinator, DIRTY_TANK_FULL))
        elif coordinator.is_h15_foamwash:
            entities.extend(
                DreameWetDryPropBinary(coordinator, key, meta)
                for key, meta in H15_FOAMWASH_BINARY_PROPS.items()
            )
            entities.extend(
                DreameWetDryAlertBinary(coordinator, meta) for meta in ALERT_BINARY_SENSORS
            )
        async_add_entities(entities)
        return

    entities = [
        DreameWetDryOnlineSensor(coordinator),
        DreameWetDryChargingSensor(coordinator),
    ]
    for key, meta in KNOWN_BINARY_PROPS.items():
        entities.append(DreameWetDryPropBinary(coordinator, key, meta))
    for meta in ALERT_BINARY_SENSORS:
        entities.append(DreameWetDryAlertBinary(coordinator, meta))
    async_add_entities(entities)


class DreameWetDryPropBinary(CoordinatorEntity[DreameWetDryCoordinator], BinarySensorEntity):
    """Binary sensor backed by a (siid, piid) property (on when value != 0)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DreameWetDryCoordinator, key: tuple[int, int], meta: dict) -> None:
        super().__init__(coordinator)
        self._data_key = f"{key[0]}.{key[1]}"
        self._bit_mask = meta.get("bit_mask")
        self._inverted = meta.get("inverted", False)
        self._attr_unique_id = f"{coordinator.device_id}_{meta['key']}"
        self._attr_translation_key = meta["key"]
        self._attr_icon = meta.get("icon")
        if dc := _BINARY_DEVICE_CLASSES.get(meta.get("device_class")):
            self._attr_device_class = dc
        if meta.get("diagnostic"):
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = build_device_info(coordinator)

    @property
    def is_on(self) -> bool | None:
        val = self.coordinator.data.get(self._data_key)
        if val is None:
            return None
        try:
            ival = int(val)
        except (ValueError, TypeError):
            return None
        if self._inverted:
            return {0: True, 1: False}.get(ival)
        if self._bit_mask is not None:
            return (ival & self._bit_mask) != 0
        return ival != 0


class DreameWetDryAlertBinary(CoordinatorEntity[DreameWetDryCoordinator], BinarySensorEntity):
    """Specific alert backed by a single bit (or bit field) of a warn/error prop.

    On when (value & bit_mask) != 0. Several of these can share one property
    (e.g. multiple bits of 4.2). The raw warn/error value comes from MQTT push
    and the periodic iotstatus refresh, so the alert survives a HA restart.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: DreameWetDryCoordinator, meta: dict) -> None:
        super().__init__(coordinator)
        self._data_key = meta["data_key"]
        self._bit_mask = meta["bit_mask"]
        self._attr_unique_id = f"{coordinator.device_id}_{meta['key']}"
        self._attr_translation_key = meta["key"]
        self._attr_icon = meta.get("icon")
        if dc := _BINARY_DEVICE_CLASSES.get(meta.get("device_class")):
            self._attr_device_class = dc
        self._attr_device_info = build_device_info(coordinator)

    @property
    def is_on(self) -> bool | None:
        val = self.coordinator.data.get(self._data_key)
        if val is None:
            return None
        try:
            return (int(val) & self._bit_mask) != 0
        except (ValueError, TypeError):
            return None


class _BaseBinary(CoordinatorEntity[DreameWetDryCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: DreameWetDryCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.device_id}_{key}"
        self._attr_device_info = build_device_info(coordinator)


class DreameWetDryOnlineSensor(_BaseBinary):
    _attr_translation_key = "online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: DreameWetDryCoordinator) -> None:
        super().__init__(coordinator, "online")

    @property
    def is_on(self) -> bool:
        # Cloud-reported device state, refreshed by the 5-min snapshot poll.
        # Fall back to the live MQTT feed if the last cloud poll failed.
        if getattr(self.coordinator, "cloud_available", True):
            snap = self.coordinator.snapshot or self.coordinator.device_info_raw
            online = snap.get("online")
            if online is not None:
                return bool(online)
        mqtt = self.coordinator.mqtt
        return bool(mqtt and mqtt.connected)


class DreameWetDryChargingSensor(_BaseBinary):
    _attr_translation_key = "charging"
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING
    _attr_icon = "mdi:battery-charging"

    def __init__(self, coordinator: DreameWetDryCoordinator) -> None:
        super().__init__(coordinator, "charging")

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.is_pro_heat:
            state = self.coordinator.data.get("1.28")
            try:
                return int(state) in {4, 15} if state is not None else None
            except (TypeError, ValueError):
                return None
        group = self.coordinator.data.get("status_group")
        if self.coordinator.has_mix_layout and group is None:
            return None
        return group == "charging"


class DreameWetDryMappedAlert(CoordinatorEntity[DreameWetDryCoordinator], BinarySensorEntity):
    """An exact model-specific field match, including multi-bit fault codes."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:alert-circle-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, meta: dict) -> None:
        super().__init__(coordinator)
        self._meta = meta
        self._attr_unique_id = f"{coordinator.device_id}_{meta['key']}"
        if (
            coordinator.is_t16
            and meta["key"] in T16_ALERT_TRANSLATION_KEYS
        ):
            self._attr_translation_key = T16_ALERT_TRANSLATION_KEYS[meta["key"]]
        else:
            self._attr_name = meta["name"]
        self._attr_device_info = build_device_info(coordinator)

    def _check_field(
        self, data_key: str, shift: int, mask: int, values: tuple[int, ...]
    ) -> bool | None:
        raw = self.coordinator.data.get(data_key)
        try:
            value = int(raw)
            if isinstance(raw, bool) or value < 0 or value != float(raw):
                return None
        except (TypeError, ValueError, OverflowError):
            return None
        return ((value >> shift) & mask) in values

    @property
    def is_on(self) -> bool | None:
        primary = self._check_field(
            self._meta["data_key"],
            self._meta["shift"],
            self._meta["field_mask"],
            self._meta["field_values"],
        )
        if (
            self.coordinator.is_t16
            and self._meta["key"] == "h15_warn_0_1"
        ):
            fault = self._check_field("4.2", 23, 1, (1,))
            if primary is True or fault is True:
                return True
            if primary is False or fault is False:
                return False
            return None
        return primary

    @property
    def extra_state_attributes(self) -> dict:
        source = f"Dreamehome {self.coordinator.profile.settings.name} warning table"
        return {"property": self._meta["data_key"], "raw_value": self.coordinator.data.get(self._meta["data_key"]),
                "mapping_status": self._meta.get("confidence", "plugin"), "mapping_source": source}
