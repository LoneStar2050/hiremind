from app.agent.graph import insert_job_ids

A, B = "https://jobs.example/a-76084", "https://jobs.example/b"
IDS = {A: 1433, B: 12}


def test_adds_missing_ids_only():
    reply = f"Jobs:\n1. [Engineer (76084)]({A}), IQ Plus\n2. [Dev]({B}) (#12), Acme"
    assert insert_job_ids(reply, IDS) == (
        f"Jobs:\n1. [Engineer (76084)]({A}) (#1433), IQ Plus\n2. [Dev]({B}) (#12), Acme")


def test_longer_id_is_not_mistaken_for_this_one():
    assert insert_job_ids(f"[Dev]({B}), see #123", IDS) == f"[Dev]({B}) (#12), see #123"


def test_bare_url_keeps_its_punctuation():
    assert insert_job_ids(f"Apply at {B}.", IDS) == f"Apply at {B} (#12)."


def test_other_links_are_untouched():
    reply = "Learn it at [docs](https://docs.python.org/3/)."
    assert insert_job_ids(reply, IDS) == reply
