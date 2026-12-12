import pytest

from app.agent.tools import location_label


@pytest.mark.parametrize("location, remote, label", [
    ("Winterthur", True, "Remote (Winterthur)"),
    ("Remote", True, "Remote"),
    ("Remote job", True, "Remote"),
    ("Homeoffice", True, "Remote"),
    ("Werken op afstand", True, "Remote"),
    ("Berlin or Remote", True, "Berlin or Remote"),
    (None, True, "Remote"),
    ("Berlin", False, "Berlin"),
    ("", False, "Location not given"),
])
def test_location_label(location, remote, label):
    assert location_label(location, remote) == label
