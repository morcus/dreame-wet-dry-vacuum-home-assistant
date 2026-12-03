"""H15 profile isolation regressions."""
from custom_components.dreame_wet_dry_vacuum.const import (
    H15_PROPERTY_META,
    KNOWN_SELECT_PROPS,
    is_h15_pro_heat,
)


def test_h14_and_h15_traction_keep_distinct_values():
    # These devices deliberately interpret the same property differently.
    assert KNOWN_SELECT_PROPS[(23, 1)]["options"] == {
        1: "light", 0: "balanced", 2: "strong",
    }
    assert H15_PROPERTY_META[(23, 1)]["value_map"] == {
        0: "Balanced", 1: "Gentle", 2: "Turbo",
    }
    assert not is_h15_pro_heat("dreame.hold.w2306e")
    assert not is_h15_pro_heat(None)
    assert is_h15_pro_heat("dreame.hold.w2449e")

