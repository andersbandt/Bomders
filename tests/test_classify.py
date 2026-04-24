from __future__ import annotations

import pytest

from app.classify import classify


@pytest.mark.parametrize("desc, value, footprint, expected", [
    # Capacitors — description wins
    ("Unpolarized capacitor", "100n", "Capacitor_SMD:C_0402", "capacitor"),
    (None, "10u", "Capacitor_SMD:C_0805_2012Metric", "capacitor"),
    # Resistors
    ("RES 10K OHM 1% 1/10W 0603", "10k", "Resistor_SMD:R_0603", "resistor"),
    (None, None, "Resistor_SMD:R_0402_1005Metric", "resistor"),
    # Inductors
    (None, "4.7u", "Inductor_SMD:L_0805", "inductor"),
    # LEDs (before diode)
    ("Red LED", "Red", "LED_0603", "led"),
    # Diodes
    ("Schottky diode 40V", "BAT54", "SOT-23", "diode"),
    ("TVS diode", None, None, "diode"),
    # MCU (before IC)
    ("IC RF TXRX+MCU BLE 48QFN", "NRF52832-QFAA-R", "QFN-48", "mcu"),
    ("STM32F407VGT6", None, "LQFP-100", "mcu"),
    # RF
    ("RF ANTENNA Bluetooth, WLAN, Zigbee", None, None, "antenna"),
    # Crystals
    (None, "16MHz", "Crystal_SMD", "crystal"),
    ("Crystal 8MHz", None, None, "crystal"),
    # Connectors
    ("CONN HEADER VERT 10POS 1.27MM", None, None, "connector"),
    # Display
    ("SSD1306 OLED", None, "128x64OLED", "display"),
    # Unknown
    (None, None, None, None),
    ("widget", None, None, None),
])
def test_classify(desc, value, footprint, expected):
    assert classify(description=desc, value=value, footprint=footprint) == expected
