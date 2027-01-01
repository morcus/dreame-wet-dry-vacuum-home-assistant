"""Dreame wet & dry vacuum integration for Home Assistant."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_PASSWORD,
    CONF_USERNAME,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import DreameAPI, DreameAPIError, DreameAuthError
from .const import (
    ALERT_BINARY_SENSORS,
    CONF_COUNTRY,
    CONF_DEVICE_ID,
    CONF_PROFILE,
    CONF_REGION,
    DETERGENT_RATIO_KEY,
    H15_ALERT_BINARY_SENSORS,
    H15_CONTROL_KEYS,
    H15_PRIMARY_ALERT_KEYS,
    H15_PRIMARY_SELECT_KEYS,
    H15_SELECT_SETTINGS,
    KNOWN_BINARY_PROPS,
    KNOWN_BUTTON_PROPS,
    KNOWN_MQTT_PROPS,
    KNOWN_NUMBER_PROPS,
    KNOWN_SELECT_PROPS,
    KNOWN_SWITCH_PROPS,
    KNOWN_TIME_PROPS,
    LEGACY_COUNTRY,
    PROFILE_SCHEMA_KEY,
    h15_sensor_is_optional,
)
from .coordinator import DreameWetDryCoordinator
from .models import GENERIC, H14_PRO, get_profile

_LOGGER = logging.getLogger(__name__)

_H15_ENTITY_SCHEMA_KEY = "_h15_entity_schema"
_H15_ENTITY_SCHEMA_VERSION = 2
_H15_CONTROLS_SCHEMA_KEY = "_h15_controls_schema"
_H14_LAYOUT_SCHEMA_KEY = "_h14_layout_schema"
_T16_ENTITY_SCHEMA_KEY = "_t16_entity_schema"
_T16_ENTITY_SCHEMA_VERSION = 1
_H15_PRO_ENTITY_SCHEMA_KEY = "_h15_pro_entity_schema"
_VACUUM_ENTITY_SCHEMA_KEY = "_vacuum_entity_removed"
_H15_MAPPING_BUTTON_REMOVED_KEY = "_h15_mapping_button_removed"
_MAPPING_SENSOR_REMOVED_KEY = "_mapping_sensor_removed"
_H15_WATER_ALERT_MERGED_KEY = "_h15_water_alert_merged"
_H15_DETERGENT_RATIO_REMOVED_KEY = "_h15_detergent_ratio_removed"
_GENERIC_SENSORS_REMOVED_KEY = "_generic_sensors_removed"

_H14_REMOVED_SENSORS: tuple[str, ...] = (
    "4.5",
    "4.6",
    "4.7",
    "7.7",
    "20.3",
    "21.7",
    "22.7",
    "consumable_back_brush",
    "16.3",
)
_H14_REMOVED_NUMBERS: tuple[str, ...] = ("brush_speed", "time_dry_value")
_H14_DISABLED_SENSORS: tuple[str, ...] = (
    "1.28",
    "1.49",
    "6.7",
    "19.3",
    "4.3",
    "1.55",
    "1.56",
    "1.57",
    "1.68",
    "1.69",
)

type DreameWetDryConfigEntry = ConfigEntry[DreameWetDryCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: DreameWetDryConfigEntry) -> bool:
    """Set up Dreame wet & dry vacuum from a config entry."""
    if CONF_COUNTRY not in entry.data:
        # Entries created before country support always logged in with "DE"
        # on their stored region (default "eu"). Keep exactly that behaviour:
        # switching existing installs to the HA country or to auto discovery
        # could break logins that work today. New entries use the HA country.
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_COUNTRY: LEGACY_COUNTRY,
                CONF_REGION: entry.data.get(CONF_REGION, "eu"),
            },
        )

    country = str(entry.data.get(CONF_COUNTRY) or "").upper()
    if len(country) != 2:
        raise ConfigEntryNotReady(
            "Dreame account country is invalid; remove and re-add the integration"
        )

    api = DreameAPI(
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        region=entry.data.get(CONF_REGION, "auto"),
        country=country,
        session=async_get_clientsession(hass),
    )

    try:
        await api.login()
        devices = await api.get_devices()
    except DreameAuthError as err:
        raise ConfigEntryAuthFailed(f"Dreame credentials rejected: {err}") from err
    except DreameAPIError as err:
        raise ConfigEntryNotReady(f"Cannot connect to Dreame cloud: {err}") from err

    device_id = str(entry.data[CONF_DEVICE_ID])
    device_info = next((d for d in devices if str(d.get("did")) == str(device_id)), {})
    if not device_info.get("model"):
        try:
            device_info = await api.get_device_record(device_id, devices)
        except DreameAuthError as err:
            raise ConfigEntryAuthFailed(f"Dreame credentials rejected: {err}") from err
        except DreameAPIError as err:
            raise ConfigEntryNotReady(f"Cannot resolve saved Dreame device: {err}") from err

    if bind_domain := device_info.get("bindDomain") or device_info.get("bind_domain"):
        api.set_bind_domain(bind_domain)

    model = device_info.get("model") or entry.data.get("device_model")
    # Entries created before model profiles existed treated unknown models as
    # H14 Pro. Keep that profile on upgrade so existing users do not lose
    # working controls; new installs start in read-only generic mode.
    if not entry.data.get(PROFILE_SCHEMA_KEY):
        new_data = {**entry.data, PROFILE_SCHEMA_KEY: 1}
        detected = get_profile(model)
        if detected == GENERIC and CONF_PROFILE not in entry.options:
            hass.config_entries.async_update_entry(
                entry,
                data=new_data,
                options={**entry.options, CONF_PROFILE: H14_PRO.key},
            )
            _LOGGER.info(
                "Dreame model %s keeps the H14 Pro profile it had before; "
                "change it in the integration options",
                model or "unknown",
            )
        else:
            hass.config_entries.async_update_entry(entry, data=new_data)

    profile = get_profile(model, entry.options.get(CONF_PROFILE))
    if not profile.tested and not profile.writable:
        _LOGGER.warning(
            "Dreame model %s is not supported yet; it is loaded read-only "
            "(profile %s). Download the diagnostics of this entry and attach "
            "them to a GitHub issue to get it supported: "
            "https://github.com/morcus/dreame-wet-dry-vacuum-home-assistant/issues",
            model or "unknown",
            profile.key,
        )

    coordinator = DreameWetDryCoordinator(
        hass, entry, api, device_id, device_info, profile
    )
    # Option value this setup was built with; see _async_reload_entry.
    coordinator.profile_option = entry.options.get(CONF_PROFILE)

    # Raises ConfigEntryNotReady / ConfigEntryAuthFailed on failure
    await coordinator.async_config_entry_first_refresh()

    # The native vacuum entity duplicated the dedicated controls and looked
    # inconsistent with the device UI. Remove only the old entity created by
    # this integration, for both H14 and H15; preserve every other entity.
    if not entry.data.get(_VACUUM_ENTITY_SCHEMA_KEY):
        registry = er.async_get(hass)
        vacuum_unique_id = f"{coordinator.device_id}_vacuum"
        for entity_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity_entry.domain == "vacuum" and entity_entry.unique_id == vacuum_unique_id:
                registry.async_remove(entity_entry.entity_id)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _VACUUM_ENTITY_SCHEMA_KEY: 1}
        )

    # One-time cleanup when an existing H15 entry moves from the inherited H14
    # entity layout to the model-specific H15 profile. This removes stale
    # restored H14 sensors/controls so only entities from the H15 profile are
    # recreated below. The schema flag prevents repeated deletion on restarts.
    if (
        coordinator.is_h15_pro_heat
        and entry.data.get(_H15_ENTITY_SCHEMA_KEY, 0) < _H15_ENTITY_SCHEMA_VERSION
    ):
        registry = er.async_get(hass)
        stale_entries = er.async_entries_for_config_entry(registry, entry.entry_id)
        for stale_entry in stale_entries:
            registry.async_remove(stale_entry.entity_id)

        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                _H15_ENTITY_SCHEMA_KEY: _H15_ENTITY_SCHEMA_VERSION,
            },
        )
        _LOGGER.info(
            "Migrated H15 Pro Heat entity registry to schema version %d",
            _H15_ENTITY_SCHEMA_VERSION,
        )

    # Move only superseded H15 setting sensors into disabled diagnostics.
    # Leave H14 entries and every other H15 sensor/unique ID untouched.
    if coordinator.is_h15_pro_heat and not entry.data.get(_H15_CONTROLS_SCHEMA_KEY):
        registry = er.async_get(hass)
        superseded = {
            f"{coordinator.device_id}_h15_property_{siid}_{piid}"
            for siid, piid in H15_CONTROL_KEYS
        }
        for sensor_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                sensor_entry.domain == "sensor"
                and sensor_entry.unique_id in superseded
                and sensor_entry.disabled_by is None
            ):
                registry.async_update_entity(
                    sensor_entry.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
                )
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _H15_CONTROLS_SCHEMA_KEY: 1}
        )

    # Upgrade previous control layouts without disabling diagnostics the user
    # deliberately re-enabled after their first migration.
    if coordinator.is_h15_pro_heat and entry.data.get(_H15_CONTROLS_SCHEMA_KEY, 0) < 2:
        registry = er.async_get(hass)
        mode_ids = {f"{coordinator.device_id}_h15_property_1_{piid}" for piid in (75, 81, 82, 83)}
        for sensor_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
            if sensor_entry.domain == "sensor" and sensor_entry.unique_id in mode_ids and sensor_entry.disabled_by is None:
                registry.async_update_entity(sensor_entry.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
        hass.config_entries.async_update_entry(entry, data={**entry.data, _H15_CONTROLS_SCHEMA_KEY: 2})

    # One-time presentation cleanup. Never delete entities or alter their IDs.
    # Later user re-enabling of optional diagnostics is respected.
    if coordinator.is_h15_pro_heat and not entry.data.get("_h15_layout_schema"):
        registry = er.async_get(hass)
        prefix = f"{coordinator.device_id}_h15_property_"
        for sensor_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
            optional = False
            if sensor_entry.unique_id.startswith(prefix):
                parts = sensor_entry.unique_id[len(prefix):].split("_")
                if len(parts) == 2 and all(part.isdigit() for part in parts):
                    key = (int(parts[0]), int(parts[1]))
                    optional = h15_sensor_is_optional(key) or coordinator.props.get(key) == -1
            if sensor_entry.domain == "sensor" and optional and sensor_entry.disabled_by is None:
                registry.async_update_entity(
                    sensor_entry.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
                )
        hass.config_entries.async_update_entry(entry, data={**entry.data, "_h15_layout_schema": 1})

    if coordinator.is_h15_pro_heat and entry.data.get("_h15_layout_schema", 0) < 2:
        registry = er.async_get(hass)
        redundant = {
            *(f"{coordinator.device_id}_h15_setting_{s}_{p}" for s, p in set(H15_SELECT_SETTINGS) - H15_PRIMARY_SELECT_KEYS),
            *(f"{coordinator.device_id}_{meta['key']}" for meta in H15_ALERT_BINARY_SENSORS if meta["key"] not in H15_PRIMARY_ALERT_KEYS),
        }
        prefix = f"{coordinator.device_id}_h15_property_"
        for entity_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
            optional = entity_entry.unique_id in redundant
            if entity_entry.unique_id.startswith(prefix):
                parts = entity_entry.unique_id[len(prefix):].split("_")
                if len(parts) == 2 and all(part.isdigit() for part in parts):
                    optional = h15_sensor_is_optional((int(parts[0]), int(parts[1])))
            if optional and entity_entry.disabled_by is None:
                registry.async_update_entity(entity_entry.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
        hass.config_entries.async_update_entry(entry, data={**entry.data, "_h15_layout_schema": 2})

    # The "Refresh mapping snapshot" button was a helper used while mapping
    # the H15 properties; it is no longer created. Remove the old entity once.
    if coordinator.is_h15_pro_heat and not entry.data.get(_H15_MAPPING_BUTTON_REMOVED_KEY):
        registry = er.async_get(hass)
        button_unique_id = f"{coordinator.device_id}_h15_refresh_mapping"
        for entity_entry in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
            if entity_entry.domain == "button" and entity_entry.unique_id == button_unique_id:
                registry.async_remove(entity_entry.entity_id)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _H15_MAPPING_BUTTON_REMOVED_KEY: 1}
        )

    # The "Mapping changes" sensor compared two such snapshots: without the
    # button it always showed 0. Remove it once, on the H15 Pro Heat and T16.
    if coordinator.is_pro_heat and not entry.data.get(_MAPPING_SENSOR_REMOVED_KEY):
        registry = er.async_get(hass)
        mapping_unique_id = f"{coordinator.device_id}_h15_mapping_changes"
        for entity_entry in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
            if entity_entry.domain == "sensor" and entity_entry.unique_id == mapping_unique_id:
                registry.async_remove(entity_entry.entity_id)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _MAPPING_SENSOR_REMOVED_KEY: 1}
        )

    # "Clean water tank empty" had two entities on the H15, one for the warning
    # and one for the fault. The first one now covers both: remove the other once.
    if coordinator.is_h15_pro_heat and not entry.data.get(_H15_WATER_ALERT_MERGED_KEY):
        registry = er.async_get(hass)
        alert_unique_id = f"{coordinator.device_id}_h15_error_23_1"
        for entity_entry in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
            if entity_entry.domain == "binary_sensor" and entity_entry.unique_id == alert_unique_id:
                registry.async_remove(entity_entry.entity_id)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _H15_WATER_ALERT_MERGED_KEY: 1}
        )

    # The w2449n had a select for the cleaning solution ratio, a setting it does
    # not have: remove it once.
    if (
        coordinator.is_h15_pro_heat
        and DETERGENT_RATIO_KEY not in profile.settings.select_settings
        and not entry.data.get(_H15_DETERGENT_RATIO_REMOVED_KEY)
    ):
        registry = er.async_get(hass)
        siid, piid = DETERGENT_RATIO_KEY
        ratio_unique_id = f"{coordinator.device_id}_h15_setting_{siid}_{piid}"
        for entity_entry in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
            if entity_entry.domain == "select" and entity_entry.unique_id == ratio_unique_id:
                registry.async_remove(entity_entry.entity_id)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _H15_DETERGENT_RATIO_REMOVED_KEY: 1}
        )

    # The read-only profile has its own status and battery sensors. After a change
    # to it and back in the options, they stayed as unavailable entities on the
    # Pro Heat models: remove them once after each such change.
    if coordinator.is_pro_heat and not entry.data.get(_GENERIC_SENSORS_REMOVED_KEY):
        registry = er.async_get(hass)
        generic_unique_ids = {f"{coordinator.device_id}_{key}" for key in ("2.1", "3.1")}
        for entity_entry in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
            if entity_entry.domain == "sensor" and entity_entry.unique_id in generic_unique_ids:
                registry.async_remove(entity_entry.entity_id)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _GENERIC_SENSORS_REMOVED_KEY: 1}
        )
    elif not coordinator.is_pro_heat and _GENERIC_SENSORS_REMOVED_KEY in entry.data:
        hass.config_entries.async_update_entry(
            entry,
            data={k: v for k, v in entry.data.items() if k != _GENERIC_SENSORS_REMOVED_KEY},
        )

    # One-time H14 Pro cleanup: remove unsupported/replaced entities and
    # disable redundant diagnostics by default while preserving any entity
    # already disabled by the user or re-enabled later.
    if (
        coordinator.profile.key == "h14_pro"
        and not entry.data.get(_H14_LAYOUT_SCHEMA_KEY)
    ):
        registry = er.async_get(hass)
        did = coordinator.device_id
        to_remove = {
            *(("sensor", f"{did}_{suffix}") for suffix in _H14_REMOVED_SENSORS),
            *(("number", f"{did}_{suffix}") for suffix in _H14_REMOVED_NUMBERS),
        }
        to_disable = {
            ("sensor", f"{did}_{suffix}") for suffix in _H14_DISABLED_SENSORS
        }
        removed_count = 0
        disabled_count = 0
        for entity_entry in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
            pair = (entity_entry.domain, entity_entry.unique_id)
            if pair in to_remove:
                registry.async_remove(entity_entry.entity_id)
                removed_count += 1
            elif pair in to_disable and entity_entry.disabled_by is None:
                registry.async_update_entity(
                    entity_entry.entity_id,
                    disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                )
                disabled_count += 1
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, _H14_LAYOUT_SCHEMA_KEY: 1}
        )
        _LOGGER.info(
            "Migrated H14 Pro entity registry: removed %d, disabled %d",
            removed_count,
            disabled_count,
        )

    # One-time T16 and H15 Pro cleanup when upgrading an existing entry that
    # previously ran in read-only generic (or inherited H14) mode.
    schema_key = (
        _T16_ENTITY_SCHEMA_KEY
        if coordinator.is_t16
        else _H15_PRO_ENTITY_SCHEMA_KEY
        if coordinator.is_h15_pro
        else None
    )
    if (
        schema_key is not None
        and entry.data.get(schema_key, 0) < _T16_ENTITY_SCHEMA_VERSION
    ):
        registry = er.async_get(hass)
        did = coordinator.device_id
        stale_t16: set[tuple[str, str]] = {
            *(("sensor", f"{did}_{s}.{p}") for s, p in KNOWN_MQTT_PROPS),
            *(
                ("sensor", f"{did}_{suffix}")
                for suffix in _H14_REMOVED_SENSORS
                if suffix != "consumable_back_brush"
            ),
            *(
                ("binary_sensor", f"{did}_{m['key']}")
                for m in (*KNOWN_BINARY_PROPS.values(), *ALERT_BINARY_SENSORS)
            ),
            *(("switch", f"{did}_{m['key']}") for m in KNOWN_SWITCH_PROPS.values()),
            *(("number", f"{did}_{m['key']}") for m in KNOWN_NUMBER_PROPS.values()),
            *(("number", f"{did}_{suffix}") for suffix in _H14_REMOVED_NUMBERS),
            *(("select", f"{did}_{m['key']}") for m in KNOWN_SELECT_PROPS.values()),
            *(("button", f"{did}_{m['key']}") for m in KNOWN_BUTTON_PROPS.values()),
            *(("time", f"{did}_{m['key']}") for m in KNOWN_TIME_PROPS.values()),
        }
        removed_t16 = 0
        for entity_entry in list(
            er.async_entries_for_config_entry(registry, entry.entry_id)
        ):
            if (entity_entry.domain, entity_entry.unique_id) in stale_t16:
                registry.async_remove(entity_entry.entity_id)
                removed_t16 += 1
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, schema_key: _T16_ENTITY_SCHEMA_VERSION},
        )
        if removed_t16:
            _LOGGER.info(
                "Cleaned up %s entity registry: removed %d legacy entities",
                profile.name,
                removed_t16,
            )

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, profile.platforms)

    coordinator.start_polling()
    # Start the real-time MQTT feed after platforms are ready so a failed
    # platform setup never leaks a polling timer or MQTT thread. start()
    # builds an SSL context (blocking disk I/O), so keep it off the event loop.
    # MQTT is an optional extra: if it cannot start, keep the entry loaded on
    # the 5-minute HTTP poll instead of failing setup with platforms already
    # forwarded (which would leave entities behind an errored entry).
    try:
        await hass.async_add_executor_job(coordinator.start_mqtt)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Dreame MQTT could not start, using HTTP polling only: %s", err)
        if coordinator.mqtt:
            try:
                await hass.async_add_executor_job(coordinator.mqtt.stop)
            except Exception:
                _LOGGER.debug("Dreame MQTT cleanup failed", exc_info=True)
        coordinator.mqtt = None
    # Stop the MQTT thread on Home Assistant shutdown, before the event loop
    # closes, so a late message cannot hit a closed loop.
    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, coordinator.async_on_ha_stop)
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    return True


async def _async_reload_entry(
    hass: HomeAssistant, entry: DreameWetDryConfigEntry
) -> None:
    """Reload the config entry when the device profile option changes.

    The listener also fires on data-only updates, e.g. a re-authentication,
    which already reloads the entry itself: reloading again here would run
    two reloads at once.
    """
    if entry.options.get(CONF_PROFILE) == entry.runtime_data.profile_option:
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: DreameWetDryConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator = entry.runtime_data
    unloaded = await hass.config_entries.async_unload_platforms(
        entry, coordinator.profile.platforms
    )
    if unloaded:
        coordinator.stopping = True
        coordinator.stop_polling()
        if coordinator.mqtt:
            await hass.async_add_executor_job(coordinator.mqtt.stop)
    return unloaded
