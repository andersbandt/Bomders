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
