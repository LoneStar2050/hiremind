import pytest

from app.limits import parse_rate


@pytest.mark.parametrize("rate, expected", [("30/minute", (30, 60)), ("10/15 minutes", (10, 900)), ("5 / hour", (5, 3600))])
def test_parse_rate(rate, expected):
    assert parse_rate(rate) == expected


def test_bad_rate():
    with pytest.raises(ValueError):
        parse_rate("lots")
