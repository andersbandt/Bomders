from __future__ import annotations

import pytest

from app.services.matching import _levenshtein, _match_type


@pytest.mark.parametrize("a, b, expected", [
    ("FTSH-105-01-F-D",   "FTSH-105-01-F-D-K",  "prefix"),   # user's exact case
    ("FTSH-105-01-F-D-K", "FTSH-105-01-F-D",    "prefix"),   # reversed
    ("NRF52833",          "NRF52833-QDAA-R7",   "prefix"),   # shorter prefix
    ("10118193",          "10118193-0001LF",     "prefix"),   # numeric prefix
    ("BQ24090DGQ",        "BQ24090DGQT",         "prefix"),   # 1 char short
    ("BQ24090DGQT",       "BQ24090DGQX",         "edit"),     # 1 char diff
    ("RC0402FR-0710KL",   "RC0402FR-0710KLP",    "prefix"),
    ("TOTALLY-DIFFERENT", "FTSH-105-01-F-D",     None),
    ("ABC",               "XYZ",                 None),
])
def test_match_type(a, b, expected):
    assert _match_type(a.upper(), b.upper()) == expected


@pytest.mark.parametrize("a, b, expected", [
    ("kitten",  "sitting", 3),
    ("abc",     "abc",     0),
    ("abc",     "axc",     1),
    ("",        "abc",     3),
    ("FTSH-105-01-F-D", "FTSH-105-01-F-D-K", 2),
])
def test_levenshtein(a, b, expected):
    assert _levenshtein(a, b) == expected
