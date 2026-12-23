import pytest

from app.services import short_location
from app.workers.regions import locate, our_countries_first


@pytest.mark.parametrize("raw, expected", [
    ("Auckland", "Auckland, New Zealand"),
    ("Auckland, NZ", "Auckland, New Zealand"),
    ("Auckland | New Zealand", "Auckland, New Zealand"),
    ("Auckland, , New Zealand", "Auckland, New Zealand"),
    ("New Zealand; Auckland", "Auckland, New Zealand"),
    ("NZ: Wellington: Xero One (19-23 Taranaki St)", "Wellington, Xero One, New Zealand"),
    ("Canterbury, England, United Kingdom", "Canterbury, England, United Kingdom"),  # not the NZ one
    ("Hamilton, GB", "Hamilton, United Kingdom"),
    ("Hamilton, Ontario", None),
    ("Dublin, OH", None),
    ("Melbourne, FL", None),
    ("Long Beach, CA", None),
    ("San Francisco; Sydney", "Sydney, Australia"),
    ("Bengaluru, India", "Bengaluru, India"),
    ("Buenos Aires", None),
    ("", None),
    (None, None),
    ("Plymouth, IN, United States", None),
    ("Wilmington, DE, USA", None),
    ("Indianapolis, IN, United States of America; Bangalore, IN", "Bangalore, India"),
])
def test_locate(raw, expected):
    assert locate(raw) == expected


def test_our_countries_are_not_cut_off():
    many = ", ".join(f"Country number {i}" for i in range(40)) + ", New Zealand"
    out = our_countries_first(many)
    assert out.startswith("New Zealand, Country number 0") and len(out) <= 255


def test_short_location():
    assert short_location("Auckland, New Zealand") == "Auckland, New Zealand"
    assert short_location("New Zealand, A, B, C, D, E") == "New Zealand, A, B + 3 more"
