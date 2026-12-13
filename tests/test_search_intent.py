import pytest

from app.search.intent import build_filters, clean_place, is_entry_level, parse_query

PLACES = {"berlin": 273, "amsterdam": 118, "remote": 60, "essen": 2, "nice": 9}


@pytest.mark.parametrize("query, text, level, place, remote", [
    ("backend internships in Berlin", "backend", "intern", "berlin", False),
    ("Find me remote Python jobs", "python", None, None, True),
    ("machine learning engineer Amsterdam", "machine learning engineer", None, "amsterdam", False),
    ("junior data analyst", "junior data analyst", "junior", None, False),
    ("on-site python jobs", "python", None, None, False),
    ("frontend react developer", "frontend react developer", None, None, False),
    ("internal communications", "internal communications", None, None, False),
    ("jobs in München", "jobs in München", None, "münchen", False),  # nothing left, so keep the original
])
def test_parse_query(query, text, level, place, remote):
    i = parse_query(query, PLACES)
    assert (i.text, i.level, i.place, i.remote) == (text, level, place, remote)


def test_rare_place_needs_a_preposition():
    assert parse_query("essen delivery app", PLACES).place is None
    assert parse_query("nurse in Essen", PLACES).place == "essen"


def test_skills_are_canonical_and_not_double_counted():
    assert parse_query("react.js and postgres developer").skills == {"react": "react.js", "postgresql": "postgres"}
    assert parse_query("javascript developer").skills == {"javascript": "javascript"}
    assert parse_query("c++ engineer").skills == {"c++": "c++"}


def test_filters_drop_skills_before_place_before_level():
    filters = build_filters(parse_query("remote python internship in Berlin", PLACES))
    assert list(filters) == ["remote", "internship", "in Berlin", "python"]


def test_plain_query_has_no_filters():
    assert build_filters(parse_query("marketing manager", PLACES)) == {}


def test_clean_place():
    assert clean_place("Berlin, Germany") == "berlin"
    assert clean_place("Remote") == clean_place("") == ""


def test_nz_means_new_zealand():
    assert "new zealand" in parse_query("software engineer NZ", PLACES).place_info.names
    assert parse_query("jobs in New Zealand", PLACES).place == "new zealand"


@pytest.mark.parametrize("query, visa, text", [
    ("software engineer jobs with visa sponsorship", True, "software engineer"),
    ("data analyst that sponsors visas in Berlin", True, "data analyst"),
    ("python developer, no visa sponsorship needed", False, "python developer"),
    ("sponsorship manager", False, "sponsorship manager"),
    ("payments analyst at visa", False, "payments analyst visa"),
])
def test_visa(query, visa, text):
    i = parse_query(query, PLACES)
    assert (i.visa, i.text) == (visa, text)
    assert ("visa sponsorship" in build_filters(i, [1])) == visa


def test_entry_level_titles():
    assert parse_query("new grad python jobs").level == parse_query("early career designer").level == "junior"
    for title in ("Junior Software Engineer", "Commercial Graduate", "Associate Software Engineer"):
        assert is_entry_level(title)
    for title in ("Graduate Talent Partner", "Early Career Recruiter", "Software Engineer", "Senior Associate Engineer"):
        assert not is_entry_level(title)
