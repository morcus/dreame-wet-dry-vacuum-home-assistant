"""Per-model profiles: which features a Dreame wet & dry model gets.

Idea adapted from the rickylabs fork
(https://github.com/rickylabs/dreame-wet-dry-vacuum-home-assistant).
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from homeassistant.const import Platform

from .const import (
    DETERGENT_RATIO_KEY,
    FAMILY_T16,
    H14_DUAL_MODELS,
    H14_PRO_MODELS,
    H15_FOAMWASH_MODELS,
    H15_MIX_MODELS,
    H15_PRO_HEAT_MODEL_N,
    H15_PRO_HEAT_MODELS,
    H15_PRO_MODELS,
    H15_VOICE_LANGUAGE_MAP_N,
    PRO_HEAT_TABLES,
    T16_PRO_HEAT_MODEL,
    T16_PRO_STEAM_MODEL,
    SettingsTables,
)

PROFILE_AUTO = "auto"


@dataclass(frozen=True)
class ModelProfile:
    """Feature profile assigned to a Dreame wet & dry vacuum model."""

    key: str
    name: str
    # False with writable=True: experimental, some controls are not confirmed on
    # a real vacuum yet (marked as such in the README).
    tested: bool
    writable: bool
    platforms: tuple[Platform, ...]
    # Settings tables of the models using the Pro Heat engine (H15 / T16).
    settings: SettingsTables | None = None

    @property
    def is_t16(self) -> bool:
        """Return whether the model belongs to the T16 family."""
        return self.settings is not None and self.settings.family == FAMILY_T16


H14_PRO = ModelProfile(
    key="h14_pro",
    name="H14 Pro",
    tested=True,
    writable=True,
    platforms=(
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.SWITCH,
        Platform.NUMBER,
        Platform.SELECT,
        Platform.BUTTON,
        Platform.TIME,
    ),
)

# H14 Dual (dreame.hold.w2318b / w2318e): reports the H14 Pro properties plus a
# second roller brush (7.7), so it uses the H14 Pro sensors and controls.
H14_DUAL = ModelProfile(
    key="h14_dual",
    name="H14 Dual",
    tested=True,
    writable=True,
    platforms=H14_PRO.platforms,
)

H15_PRO_HEAT = ModelProfile(
    key="h15_pro_heat",
    name="H15 Pro Heat",
    tested=True,
    writable=True,
    platforms=(
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.SWITCH,
        Platform.NUMBER,
        Platform.SELECT,
        Platform.BUTTON,
        Platform.UPDATE,
    ),
    settings=PRO_HEAT_TABLES["h15_pro_heat"],
)

# H15 Pro (dreame.hold.w2448e): the Pro Heat engine with the settings of the
# app's own code for this model; no control is confirmed through Home Assistant yet.
H15_PRO = ModelProfile(
    key="h15_pro",
    name="H15 Pro",
    tested=False,
    writable=True,
    platforms=(*H15_PRO_HEAT.platforms, Platform.TIME),
    settings=PRO_HEAT_TABLES["h15_pro"],
)

H15_MIX = ModelProfile(
    key="h15_mix",
    name="H15 Mix",
    tested=True,
    writable=True,
    platforms=(Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON),
)

# H15 Pro FoamWash (dreame.hold.w2515e): H15 Mix telemetry. Settings and
# commands confirmed on a real device (issue #19), except the reset buttons, which
# match the app's code.
H15_FOAMWASH = ModelProfile(
    key="h15_foamwash",
    name="H15 Pro FoamWash",
    tested=True,
    writable=True,
    platforms=(
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.SWITCH,
        Platform.NUMBER,
        Platform.SELECT,
        Platform.BUTTON,
        Platform.TIME,
    ),
    settings=PRO_HEAT_TABLES["h15_foamwash"],
)

# T16 Pro Heat (dreame.hold.w2625l): verified against the Dreamehome app on EU
# hardware (custom cleaning modes, 4-level detergent dosing, 95 °C wash & dry
# base, native schedule time picker, CleanLog history).
T16_PRO_HEAT = ModelProfile(
    key="t16_pro_heat",
    name="T16 Pro Heat",
    tested=True,
    writable=True,
    platforms=(*H15_PRO_HEAT.platforms, Platform.TIME),
    settings=PRO_HEAT_TABLES["t16_pro_heat"],
)

# T16 Pro Steam (dreame.hold.w2619e): mapped from diagnostics and app
# screenshots. Suction, water level, cleaning mode, detergent and MQTT push are
# confirmed on a real device; the self-cleaning mode, traction, lights and balance
# boost are not.
T16_PRO_STEAM = ModelProfile(
    key="t16_pro_steam",
    name="T16 Pro Steam",
    tested=False,
    writable=True,
    platforms=T16_PRO_HEAT.platforms,
    settings=PRO_HEAT_TABLES["t16_pro_steam"],
)

GENERIC = ModelProfile(
    key="generic",
    name="Generic (read-only)",
    tested=False,
    writable=False,
    platforms=(
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
    ),
)

PROFILES_BY_KEY: dict[str, ModelProfile] = {
    profile.key: profile
    for profile in (
        H14_PRO,
        H14_DUAL,
        H15_PRO_HEAT,
        H15_PRO,
        H15_MIX,
        H15_FOAMWASH,
        T16_PRO_HEAT,
        T16_PRO_STEAM,
        GENERIC,
    )
}

MODEL_PROFILES: dict[str, ModelProfile] = {
    **{model: H14_PRO for model in H14_PRO_MODELS},
    **{model: H14_DUAL for model in H14_DUAL_MODELS},
    **{model: H15_PRO_HEAT for model in H15_PRO_HEAT_MODELS},
    **{model: H15_PRO for model in H15_PRO_MODELS},
    **{model: H15_MIX for model in H15_MIX_MODELS},
    **{model: H15_FOAMWASH for model in H15_FOAMWASH_MODELS},
    T16_PRO_HEAT_MODEL: T16_PRO_HEAT,
    T16_PRO_STEAM_MODEL: T16_PRO_STEAM,
}


# w2449n (issue #18): its own voice languages, and no cleaning solution ratio
# (absent from its app settings, and refused by the vacuum with code -1).
_W2449N_TABLES = replace(
    H15_PRO_HEAT.settings,
    select_settings={
        **{
            key: options
            for key, options in H15_PRO_HEAT.settings.select_settings.items()
            if key != DETERGENT_RATIO_KEY
        },
        (1, 17): H15_VOICE_LANGUAGE_MAP_N,
    },
    primary_select_keys=H15_PRO_HEAT.settings.primary_select_keys - {DETERGENT_RATIO_KEY},
    control_keys=H15_PRO_HEAT.settings.control_keys - {DETERGENT_RATIO_KEY},
)

# Models whose settings differ slightly from the other models of their profile.
MODEL_VARIANTS: dict[tuple[str, str], ModelProfile] = {
    (H15_PRO_HEAT.key, H15_PRO_HEAT_MODEL_N): replace(
        # Traction, moisture sensitivity and schedule not confirmed yet (issue #18).
        H15_PRO_HEAT, settings=_W2449N_TABLES, tested=False
    ),
}


def get_profile(model: str | None, override: str | None = None) -> ModelProfile:
    """Resolve the profile for a Dreame model, honoring an explicit override."""
    normalized = (model or "").strip().lower()
    if override and override in PROFILES_BY_KEY:
        profile = PROFILES_BY_KEY[override]
    else:
        profile = MODEL_PROFILES.get(normalized, GENERIC)
    return MODEL_VARIANTS.get((profile.key, normalized), profile)
