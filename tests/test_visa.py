import pytest

from app.visa import visa_sponsorship


@pytest.mark.parametrize("text, expected", [
    ("This role is open to visa sponsorship and relocation assistance.", "yes"),
    ("✈️ We can help you relocate to the UK ✅ We can sponsor visas 📍London", "yes"),
    ("We offer visa sponsorship but we do not cover relocation.", "yes"),
    ("<p>We are unable to offer visa sponsorship for this role.</p>", "no"),
    ("We do not sponsor visas.", "no"),
    ("Right to work in the UK without sponsorship", "no"),
    ("We don’t currently sponsor work visas.", "no"),
    ("Visa sponsorship: We do sponsor visas! However, we can't sponsor visas for every role.", "some"),
    ("We can sponsor visas for the UK (not Spain)", "some"),
    ("We can sponsor visas to Germany; for any other country, you need existing right to work.", "some"),
    # Not about hiring, or doesn't say either way
    ("Experience with Visa and Mastercard scheme rules", None),
    ("Cultivate executive sponsorship across business units", None),
    ("You must have the right to work in New Zealand.", None),
    ("Will you now or in the future require visa sponsorship?", None),
    ("If you need visa sponsorship, please tell us in your application.", None),
    ("", None), (None, None),
])
def test_visa_sponsorship(text, expected):
    assert visa_sponsorship(text) == expected
