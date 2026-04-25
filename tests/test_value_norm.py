from __future__ import annotations

import pytest

from app.importers.value_norm import is_flag_value, normalize_footprint, normalize_value


@pytest.mark.parametrize("raw, expected", [
    # Equivalence-class collisions (the reason this module exists)
    ("0.1uF", "100n"),
    ("100nF", "100n"),
    ("100n", "100n"),
    ("0.1u", "100n"),
    ("4.7uF", "4.7u"),
    ("4u7", "4.7u"),
    ("4.7u", "4.7u"),
    ("10k", "10k"),
    ("10000", "10k"),
    ("10kOhm", "10k"),
    ("10kΩ", "10k"),
    ("1k", "1k"),
    ("1000", "1k"),
    # Resistor "R" decimal-separator form
    ("4R7", "4.7"),
    ("10R", "10"),
    # Picofarad + sub-µ range
    ("1.2pF", "1.2p"),
    ("100pF", "100p"),
    # Unit stripping
    ("16MHz", "16M"),
    ("10uH", "10u"),
    # Non-values pass through untouched
    ("NC", "NC"),
    ("SSD1306", "SSD1306"),
    ("NRF52832-QFAA-R", "NRF52832-QFAA-R"),
    ("DNP", "DNP"),
    # Edge cases
    (None, None),
    ("", ""),
    ("   ", ""),
])
def test_normalize_value(raw, expected):
    assert normalize_value(raw) == expected


def test_normalize_value_collapses_equivalent_caps():
    # The headline use case: DersReflow's "100nF" and WWD's "0.1uF" hit the same key.
    assert normalize_value("100nF") == normalize_value("0.1uF")
    assert normalize_value("4.7uF") == normalize_value("4u7")


@pytest.mark.parametrize("value, expected", [
    ("NC", True), ("nc", True), (" DNP ", True), ("N/A", True), ("?", True),
    ("100nF", False), ("SSD1306", False), ("10k", False), (None, False), ("", False),
])
def test_is_flag_value(value, expected):
    assert is_flag_value(value) is expected


@pytest.mark.parametrize("raw, expected", [
    # Standard KiCad passive footprints
    ("Capacitor_SMD:C_0402_1005Metric_Pad0.74x0.62mm_HandSolder", "C_0402"),
    ("Capacitor_SMD:C_0603_1608Metric_Pad1.05x0.95mm_HandSolder", "C_0603"),
    ("Resistor_SMD:R_0402_1005Metric_Pad0.72x0.64mm_HandSolder",  "R_0402"),
    ("Inductor_SMD:L_0603_1608Metric_Pad1.05x0.95mm_HandSolder",  "L_0603"),
    ("LED_SMD:LED_0402_1005Metric",                               "LED_0402"),
    # TestPoint
    ("TestPoint:TestPoint_Pad_D1.0mm",                            "TP"),
    # Non-passive footprints: strip library prefix
    ("aaa_ic_f:QFN40_5X5_DQ_NOR",              "QFN40_5X5_DQ_NOR"),
    ("aaa_connector_f:CON_5051104096_MOL",      "CON_5051104096_MOL"),
    ("Package_TO_SOT_SMD:SOT-23_Handsoldering", "SOT-23_Handsoldering"),
    # No colon → pass through unchanged
    ("SOT-23-6L_TCP",                           "SOT-23-6L_TCP"),
    # Edge cases
    (None,  None),
    ("",    ""),
])
def test_normalize_footprint(raw, expected):
    assert normalize_footprint(raw) == expected
