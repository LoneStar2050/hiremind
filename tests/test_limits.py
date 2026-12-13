import pytest

from app.limits import parse_rate


@pytest.mark.parametrize("rate, expected", [("30/minute", (30, 60)), ("10/15 minutes", (10, 900)), ("5 / hour", (5, 3600))])
def test_parse_rate(rate, expected):
    assert parse_rate(rate) == expected


def test_bad_rate():
    with pytest.raises(ValueError):
        parse_rate("lots")


def test_visitor_address_ignores_made_up_part(monkeypatch):
    from starlette.requests import Request

    from app.main import settings, visitor_address

    request = Request({"type": "http", "client": ("172.18.0.1", 1), "headers": [(b"x-forwarded-for", b"9.9.9.9, 203.0.113.7")]})
    monkeypatch.setattr(settings, "trust_proxy_ip", True)
    assert visitor_address(request) == "203.0.113.7"
    request.scope["headers"] = [(b"x-forwarded-for", b"2001:db8:1:2:3:4:5:6")]
    assert visitor_address(Request(request.scope)) == "2001:db8:1:2::/64"
    monkeypatch.setattr(settings, "trust_proxy_ip", False)
    assert visitor_address(request) == "172.18.0.1"
