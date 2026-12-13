import pytest

from app.agent.graph import insert_visa_labels

URL = "https://jobs.example/a"
YES, SOME, NO = "Visa sponsorship", "Visa sponsorship in some cases", "No visa sponsorship"
JOB = f"1. [Engineer]({URL}) (#7), Acme, London"


@pytest.mark.parametrize("line, label, expected", [
    (JOB, SOME, f"{JOB} ({SOME})"),                                 # forgotten
    (f"{JOB} - {YES}", SOME, f"{JOB} ({SOME})"),                    # overstated
    (f"{JOB}, **{SOME}**", SOME, f"{JOB} ({SOME})"),                # already there: not repeated
    (f"{JOB} ({NO})", NO, f"{JOB} ({NO})"),
    (f"{JOB} - {YES}", None, JOB),                                  # the post never says so
    (f"{JOB}, {YES} not mentioned", None, f"{JOB}, {YES} not mentioned"),
    (f"You can apply [here]({URL}).", YES, f"You can apply [here]({URL})."),  # a sentence, not a listed job
    (f"1. [{YES} Manager]({URL}), Acme", None, f"1. [{YES} Manager]({URL}), Acme"),
])
def test_labels(line, label, expected):
    assert insert_visa_labels(f"Jobs:\n{line}\nBye", {URL: label}) == f"Jobs:\n{expected}\nBye"


def test_other_links_are_untouched():
    reply = "- Learn it at [docs](https://docs.python.org/3/)"
    assert insert_visa_labels(reply, {URL: YES}) == reply
