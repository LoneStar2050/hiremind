import asyncio

from app import tailor
from app.schemas import KeywordCheck, KeywordChecks, KeywordSuggestion, ResumeTailoring
from app.tailor import is_quoted, proven_keywords, supported_keywords

RESUME = "Backend Intern\n- Wrote pytest tests for the\n  payments module\nSkills: Python, JavaScript"


def test_quote_ignores_case_bullets_and_line_breaks():
    assert is_quoted("- wrote pytest tests for the payments module.", RESUME)


def test_quote_must_be_in_resume_as_whole_words():
    assert not is_quoted("Ran A/B tests on checkout", RESUME)
    assert not is_quoted("Java", RESUME)  # only JavaScript is there
    assert not is_quoted(" - ", RESUME)


def test_unsupported_keywords_are_dropped():
    result = ResumeTailoring(match_score=50, verdict="", gaps=["No GraphQL experience"], keywords_to_add=[
        KeywordSuggestion(evidence="Wrote pytest tests", keyword="automated testing"),
        KeywordSuggestion(evidence="Managed feature flags", keyword="feature flagging"),
        KeywordSuggestion(evidence="Python", keyword="GraphQL"),
        KeywordSuggestion(evidence="Skills: Python", keyword="python"),  # already in the resume
    ])
    assert [k.keyword for k in supported_keywords(result, RESUME)] == ["automated testing"]


def test_only_proven_keywords_are_kept(monkeypatch):
    async def fake_check(*_):
        return KeywordChecks(checks=[KeywordCheck(number=2, reason="", proven=False),
                                     KeywordCheck(number=1, reason="", proven=True)])  # 3 is missing

    monkeypatch.setattr(tailor, "extract_structured", fake_check)
    keywords = [KeywordSuggestion(evidence="Wrote pytest tests", keyword=k)
                for k in ("automated testing", "monitoring", "security")]
    assert [k.keyword for k in asyncio.run(proven_keywords(keywords))] == ["automated testing"]


def test_failed_check_drops_keywords(monkeypatch):
    async def broken_check(*_):
        raise RuntimeError("LLM down")

    monkeypatch.setattr(tailor, "extract_structured", broken_check)
    assert asyncio.run(proven_keywords([KeywordSuggestion(evidence="Python", keyword="scripting")])) == []
