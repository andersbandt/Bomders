"""Normalize component value strings to a canonical engineering form so that equivalent
values collapse to the same identity key.

Examples:
    "0.1uF" / "100nF" / "100n"        → "100n"
    "4.7uF" / "4u7" / "4.7u"          → "4.7u"
    "4R7" / "4.7"                     → "4.7"
    "10k" / "10000" / "10kOhm"        → "10k"
    "NC" / "SSD1306" / "DNP"          → unchanged (non-numeric)
"""
from __future__ import annotations

import re

_PREFIX_SCALE: dict[str, float] = {
    "": 1.0,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6, "μ": 1e-6, "µ": 1e-6,
    "m": 1e-3,
    "k": 1e3, "K": 1e3,
    "M": 1e6,
    "G": 1e9,
}

# Ordered largest → smallest so we pick the biggest prefix that keeps the number ≥ 1.
_CANONICAL_PREFIXES: list[tuple[str, float]] = [
    ("G", 1e9), ("M", 1e6), ("k", 1e3),
    ("", 1.0),
    ("m", 1e-3), ("u", 1e-6), ("n", 1e-9), ("p", 1e-12),
]

# Trailing unit indicators we strip before parsing the scalar.
_UNIT_SUFFIXES = ("Ohms", "ohms", "OHMS", "Ohm", "ohm", "OHM", "Ω", "Hz", "hz", "HZ",
                  "F", "f", "H", "h")

# "4u7" → (4, "u", 7)
_PATTERN_EMBEDDED = re.compile(r"^(\d+)([pnuμµmkKMG])(\d+)$")
# "10R" / "4R7" → R acts as a decimal separator AND marks ohms (no scaling)
_PATTERN_R_SEPARATOR = re.compile(r"^(\d+)R(\d*)$")
# "4.7u" / "100n" / "10" / "10k"
_PATTERN_TRAILING = re.compile(r"^(\d+(?:\.\d+)?)([pnuμµmkKMG]?)$")


def _format_engineering(base: float) -> str:
    """Express `base` (in SI base units) using an SI prefix so 1 ≤ mantissa < 1000."""
    if base == 0:
        return "0"
    abs_v = abs(base)
    for prefix, scale in _CANONICAL_PREFIXES:
        if abs_v >= scale:
            mantissa = base / scale
            # `.6g` trims trailing zeros without trailing dot.
            return f"{mantissa:.6g}{prefix}"
    return f"{base:g}"  # sub-picofarad fallback


def normalize_value(raw: str | None) -> str | None:
    """Convert a component value string to canonical engineering form.

    Returns the input unchanged if it doesn't look like a numeric value
    (e.g. part numbers, "NC", "DNP", designators).
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return s
    # Part numbers / descriptors (e.g. "SSD1306", "NC") must not be mangled.
    if not s[0].isdigit():
        return s

    # Collapse internal spaces so DK API values like "10 kOhms", "100 nF" parse correctly.
    s = s.replace(" ", "")

    # Strip trailing unit (F/H/Ω/Ohm/Hz etc.) if present and there's still digits left.
    for suffix in _UNIT_SUFFIXES:
        if s.endswith(suffix) and len(s) > len(suffix):
            s = s[:-len(suffix)].rstrip()
            break

    # "4R7" / "10R" — R is decimal separator, unit is ohms (scale = 1).
    m = _PATTERN_R_SEPARATOR.match(s)
    if m:
        int_part, frac_part = m.groups()
        return _format_engineering(float(f"{int_part}.{frac_part or '0'}"))

    # "4u7" — prefix letter is the decimal point.
    m = _PATTERN_EMBEDDED.match(s)
    if m:
        int_part, prefix, frac_part = m.groups()
        num = float(f"{int_part}.{frac_part}")
        return _format_engineering(num * _PREFIX_SCALE[prefix])

    # "4.7u" / "100n" / "10k" / "10"
    m = _PATTERN_TRAILING.match(s)
    if m:
        num_str, prefix = m.groups()
        # Long integer with no SI prefix is likely a part number (e.g. "5051104096"), not a value.
        if not prefix and "." not in num_str and len(num_str) >= 7:
            return str(raw).strip()
        return _format_engineering(float(num_str) * _PREFIX_SCALE.get(prefix, 1.0))

    return str(raw).strip()


# Placeholder / unusual value markers that should be flagged in BOMLine notes so they
# don't get silently ignored during order review.
FLAG_VALUES: frozenset[str] = frozenset({
    "NC", "DNP", "DNI", "DNL", "TBD", "TBA", "N/A", "NA", "?", "X", "XX", "???"
})


def is_flag_value(value: str | None) -> bool:
    """True if `value` is a placeholder marker like 'NC' or 'DNP' that warrants a review note."""
    if not value:
        return False
    return value.strip().upper() in FLAG_VALUES


# Generic schematic placeholders that are never MPNs.
_GENERIC_VALUE_WORDS: frozenset[str] = frozenset({
    # schematic placeholders
    "r", "c", "l", "d", "led", "q", "sw", "tp", "testpoint", "ant",
    "dnp", "nc", "tbd", "tba", "n/a", "na", "x", "?", "q_nmos",
    # colors (LED / wire / marker values)
    "red", "green", "blue", "yellow", "white", "orange", "purple",
    "black", "brown", "pink", "violet", "amber",
    # generic component descriptors that aren't real MPNs
    "fuse", "wire", "jumper", "header", "shield", "logo", "mount",
    "screw", "nut", "standoff", "spacer", "conn", "connector",
})


def _is_engineering_value(s: str) -> bool:
    """Return True if `s` looks like a numeric component value ('10k', '4.7uF', '100nF')."""
    if not s or not s[0].isdigit():
        return False
    temp = s
    for suffix in _UNIT_SUFFIXES:
        if temp.endswith(suffix) and len(temp) > len(suffix):
            temp = temp[:-len(suffix)].rstrip()
            break
    if _PATTERN_R_SEPARATOR.match(temp):
        return True
    if _PATTERN_EMBEDDED.match(temp):
        return True
    m = _PATTERN_TRAILING.match(temp)
    if m:
        num_str, prefix = m.groups()
        if not prefix and "." not in num_str and len(num_str) >= 7:
            return False  # long integer → part number, not a component value
        return True
    return False


_FP_PASSIVE_RE = re.compile(
    r"^(?:[^:]+:)?"            # optional  Library:  prefix
    r"(LED|C|R|L|FB)_"         # component type prefix + underscore
    r"(\d{4})"                  # 4-digit imperial size code (0402, 0603, …)
    r"(?:_.*)?$"                # ignore everything after the size code
)
_FP_TESTPOINT_RE = re.compile(r"^(?:[^:]+:)?TestPoint(?:_|$)", re.IGNORECASE)


def normalize_footprint(fp: str | None) -> str | None:
    """Shorten verbose KiCad passive footprint strings to a compact size code.

    Capacitor_SMD:C_0402_1005Metric_Pad0.74x0.62mm_HandSolder → C_0402
    Resistor_SMD:R_0402_1005Metric_Pad0.72x0.64mm_HandSolder  → R_0402
    Inductor_SMD:L_0603_1608Metric_Pad1.05x0.95mm_HandSolder  → L_0603
    LED_SMD:LED_0402_1005Metric                                → LED_0402
    TestPoint:TestPoint_Pad_D1.0mm                             → TP
    Everything else                                            → unchanged
    """
    if not fp:
        return fp
    s = fp.strip()
    m = _FP_PASSIVE_RE.match(s)
    if m:
        return f"{m.group(1).upper()}_{m.group(2)}"
    if _FP_TESTPOINT_RE.match(s):
        return "TP"
    if ":" in s:
        return s.split(":", 1)[1]
    return s


_FP_SIZE_RE = re.compile(r"\d{4}")


def fp_size(fp: str | None) -> str | None:
    """Extract the 4-digit imperial size code from a footprint or package string.

    "R_0402" → "0402", "0402 (1005 Metric)" → "0402", "C_0603_..." → "0603".
    Returns None if no 4-digit code is found (e.g. SOIC-8, TP, None).
    """
    if not fp:
        return None
    m = _FP_SIZE_RE.search(fp)
    return m.group(0) if m else None


def looks_like_mpn(value: str | None) -> bool:
    """Return True if `value` looks like an MPN rather than a component value or placeholder.

    Used to promote Value→MPN when the MPN column is blank in house-library BOMs.
    """
    if not value:
        return False
    s = value.strip()
    if len(s) < 3:
        return False
    if s.lower() in _GENERIC_VALUE_WORDS:
        return False
    if _is_engineering_value(s):
        return False
    return any(c.isalnum() for c in s)
