"""Keyword-based auto-classifier for component category.

Given a Part's description, value, footprint, and MPN, infer a category like
'capacitor' or 'mcu'. Designed to be run at import time ONLY when the category
is empty, so manual user overrides are never clobbered.

Categories are a small curated set — easier to filter/group than free-text tags.
"""
from __future__ import annotations

import re
from typing import Iterable

# Ordered list of (category, compiled patterns). First match wins.
# Patterns are checked against a single concatenated haystack of
# description + value + footprint + MPN + manufacturer, lowercased.
# Order matters: put specific rules before general ones (LED before diode, MCU before IC).
_RULES: list[tuple[str, list[str]]] = [
    ("antenna",     [r"\bantenna\b", r"\bant\d"]),
    ("crystal",     [r"\bcrystal\b", r"\boscillator\b", r"\btcxo\b", r"\bxtal\b", r"\bresonator\b", r"mhz\b", r"khz\b"]),
    ("led",         [r"\bled\b", r"light.?emit"]),
    ("diode",       [r"\bdiode\b", r"\bschottky\b", r"\bzener\b", r"\btvs\b", r"\brectifier\b"]),
    ("mosfet",      [r"\bmosfet\b", r"\bn.channel\b", r"\bp.channel\b", r"\bdmos\b"]),
    ("transistor",  [r"\btransistor\b", r"\bbjt\b", r"\bnpn\b", r"\bpnp\b", r"\bdarlington\b"]),
    ("capacitor",   [r"\bcapacitor\b", r"\bcap\b", r"\bmlcc\b", r"tantalum", r"electrolytic",
                     r"^c_\d", r"capacitor_smd"]),
    ("resistor",    [r"\bresistor\b", r"\bres\b(?!onator)", r"thermistor", r"^r_\d",
                     r"resistor_smd"]),
    ("inductor",    [r"\binductor\b", r"\bferrite bead\b", r"ferrite.?bead", r"^l_\d",
                     r"inductor_smd"]),
    ("mcu",         [r"\bmcu\b", r"microcontroller", r"\bstm32", r"\batmega\b", r"\batsam",
                     r"\bnrf5\d", r"\bnrf9\d", r"\besp32", r"\besp8266", r"\brp2040\b"]),
    ("rf",          [r"\bble\b", r"\bbluetooth\b", r"\bwifi\b", r"\bzigbee\b", r"\blora\b",
                     r"\brf\s?(?:tx|rx|txrx|transceiver)"]),
    ("regulator",   [r"\bldo\b", r"\bldo regulator\b", r"regulator", r"\bbuck\b", r"\bboost\b",
                     r"\bswitch.?mode\b", r"\bswitching regulator\b"]),
    ("opamp",       [r"\bop.?amp\b", r"operational amplifier"]),
    ("comparator",  [r"\bcomparator\b"]),
    ("sensor",      [r"\bsensor\b", r"\baccelerometer\b", r"\bgyroscope\b", r"\bmagnetometer\b",
                     r"\bthermocouple\b", r"humidity", r"pressure"]),
    ("display",     [r"\bdisplay\b", r"\boled\b", r"\blcd\b", r"\btft\b", r"\bssd1306\b"]),
    ("memory",      [r"\bflash\b(?! memory)", r"\beeprom\b", r"\bsram\b", r"\bnand\b", r"\bsd card\b"]),
    ("connector",   [r"\bconnector\b", r"\bheader\b", r"\breceptacle\b", r"usb", r"hdmi",
                     r"\brca\b", r"\bjst\b", r"\bmolex\b", r"\bsamtec\b", r"\bsma\b",
                     r"\bscrew terminal\b", r"\bterminal block\b"]),
    ("switch",      [r"\bswitch\b", r"\bbutton\b", r"\btactile\b", r"\bslide switch\b", r"pushbutton"]),
    ("fuse",        [r"\bfuse\b", r"polyfuse", r"resettable"]),
    ("battery",     [r"\bbattery\b", r"\bli.?po\b", r"\bcoin cell\b", r"\blipo\b"]),
    ("transformer", [r"\btransformer\b", r"\bcommon.?mode choke\b"]),
    ("relay",       [r"\brelay\b"]),
    ("crystal_osc", []),  # reserved, handled under crystal above
    ("ic",          [r"\bic\b", r"integrated circuit", r"\blogic\b"]),
]


def classify(description: str | None = None,
             value: str | None = None,
             footprint: str | None = None,
             mpn: str | None = None,
             manufacturer: str | None = None) -> str | None:
    """Return a lowercase category string, or None if no rule matches.

    Only the `description` is usually specific enough to classify, but footprint prefixes
    (C_/R_/L_ in Capacitor_SMD/Resistor_SMD/Inductor_SMD) are a reliable fallback.
    """
    haystack_parts: Iterable[str | None] = (description, value, footprint, mpn, manufacturer)
    haystack = " ".join(p for p in haystack_parts if p).lower()
    if not haystack.strip():
        return None
    for cat, patterns in _RULES:
        for pat in patterns:
            if re.search(pat, haystack):
                return cat
    return None


# Canonical list for UI display / filtering.
CATEGORIES: tuple[str, ...] = (
    "capacitor", "resistor", "inductor", "diode", "led", "mosfet", "transistor",
    "ic", "mcu", "rf", "regulator", "opamp", "comparator", "sensor", "display",
    "memory", "crystal", "antenna", "connector", "switch", "fuse", "battery",
    "transformer", "relay",
)
