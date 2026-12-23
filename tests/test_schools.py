from types import SimpleNamespace

import pytest

from app.schools import index, names_of, on_form, school_of
from app.workers.forms import read_form

MANIPAL = names_of({"name": "Manipal Institute of Technology", "other_names": ""})


def form(schools, names=MANIPAL, asks="list", required=True):
    return on_form(asks, required, index(schools), names)


@pytest.mark.parametrize("listed", ["Manipal University", "Manipal Institute of Technology (MIT), Manipal",
                                    "Manipal Academy of Higher Education", "MANIPAL INSTITUTE OF TECHNOLOGY"])
def test_finds_the_school_under_its_other_names(listed):
    assert form(["Aalto University", listed, "Other"]) == {"status": "listed", "pick": listed, "required": True}


def test_most_exact_name_wins():
    assert form(["Manipal University", "Manipal Institute of Technology"])["pick"] == "Manipal Institute of Technology"


def test_similar_schools_do_not_count():
    r = form(["Manipal University Jaipur", "Sikkim Manipal University", "Massachusetts Institute of Technology", "Other"])
    assert r["status"] == "not_listed" and r["pick"] == "Other"


def test_other_options():
    assert form(["Christian Brothers University"])["pick"] is None
    r = form(["Other - Africa", "Other - Asia Pacific"])  # don't choose for them
    assert r["pick"] is None and r["others"] == 2


def test_no_answer_without_a_school_or_a_list():
    assert form(["Other"], names=names_of({"name": "", "other_names": ""})) is None
    assert form([]) is None
    assert form([], asks="no") == {"status": "not_asked"}
    assert form([], asks="text") == {"status": "type_it"}


def test_any_school_with_its_own_other_names():
    names = names_of({"name": "VIT Vellore", "other_names": "Vellore Institute of Technology, VIT University"})
    assert form(["Vellore Institute of Technology"], names)["status"] == "listed"
    assert form(["Manipal University"], names)["status"] == "not_listed"


def person(education, **preferences):
    return SimpleNamespace(parsed={"education": education}, preferences=preferences)


def test_school_comes_from_the_education_until_they_save_one():
    line = "B.Tech CSE, Manipal Institute of Technology (2023-2027)"
    assert school_of(person([line]))["name"] == "Manipal Institute of Technology"
    assert school_of(person(["BBA, Manipal University Jaipur"]))["name"] == ""
    assert school_of(person([line], school=""))["name"] == ""  # they turned it off
    assert school_of(person([line], school="IIT Bombay"))["name"] == "IIT Bombay"
    assert school_of(None)["name"] == ""


def question(label, kind, *values, required=True):
    return {"questions": [{"label": label, "required": required,
                           "fields": [{"type": kind, "values": [{"label": v} for v in values]}]}]}


def test_read_form():
    assert read_form({"education": "education_required"}) == {"asks": "list", "required": True, "options": None}
    assert read_form({"education": "education_optional"})["required"] is False
    assert read_form(question("What college/university do you attend?", "input_text"))["asks"] == "text"
    assert read_form(question("University / College name", "input_text"))["asks"] == "text"
    r = read_form(question("Which university do you attend?", "multi_value_single_select", "IIT Delhi", "Other"))
    assert r["asks"] == "list" and r["options"] == ["IIT Delhi", "Other"]
    for label, kind, *values in [
        ("If you are currently enrolled in university, what is your expected graduation date?", "multi_value_single_select", "2027"),
        ("Any additional documents? (University Certificate, Portfolio, etc)", "input_file"),
        ("Is your university in India?", "multi_value_single_select", "Yes", "No"),
        ("LinkedIn profile", "input_text"),
        ("Please describe your university’s internship requirements in your own words.", "input_text"),
        ("How long should your internship last, according to your university requirements?", "input_text"),
        ("Which language does your university teach?", "multi_value_single_select", "Python", "Ruby", "None"),
    ]:
        assert read_form(question(label, kind, *values))["asks"] == "no", label


def test_listed_schools_move_up():
    from app.services import school_friendly_first
    ranked = [(SimpleNamespace(job=SimpleNamespace(id=i)), 0.0, {}) for i in range(40)]
    schools = {0: {"status": "not_listed", "required": True}, 1: {"status": "not_listed", "required": False},
               4: {"status": "listed"}, 35: {"status": "listed"}}
    order = [r[0].job.id for r in school_friendly_first(ranked, schools)]
    assert order[0] == 4                    # up, past better matches close by
    assert 3 <= order.index(0) <= 6         # down a little, not hidden
    assert order.index(1) < order.index(2)  # an optional question doesn't matter
    assert 18 <= order.index(35) <= 22      # a weak match doesn't jump to the top


def test_big_boards_only_give_internships():
    from app.workers.scrapers import _wanted
    assert _wanted("SIXT", "Werkstudent Marketing") and _wanted("BoschGroup", "Hardware Internship")
    assert not _wanted("SIXT", "Customer Service Agent") and not _wanted("BoschGroup", "Internal Auditor")
    assert _wanted("stripe", "Staff Engineer")
