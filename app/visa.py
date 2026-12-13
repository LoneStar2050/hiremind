"""Read what a job post says about visa sponsorship.

Returns "yes", "some" (only certain roles, countries or candidates), "no", or None when the post doesn't say,
which is most of them. Deliberately cautious: "you must have the right to work" alone isn't counted as a "no",
and Visa the card company or "executive sponsorship" must not count at all.
"""
import re
from html import unescape

LABELS = {"yes": "Visa sponsorship", "some": "Visa sponsorship in some cases", "no": "No visa sponsorship"}

# Cheap check that also works in Postgres, to skip posts that can't match
MENTIONS = r"sponsor|visas?[ -](support|assistance)|visas are|work permit"

_PERMIT = r"(?:visas?|work permits?|work authori[sz]ations?|work passes)"
_TOPIC = re.compile(
    rf"(?<!immigration/){_PERMIT}[ /-]+(?:and |& |/ |or )?(?:work permit )?(?:relocation )?(?:sponsor\w*|support|assistance)|"
    rf"sponsor(?:s|ing|ship)?(?: \S+){{0,5}}? {_PERMIT}|"
    r"(?:company|provide|offer|offering|providing|require|requiring|need|needing|eligible for|without|no|future|current) "
    r"(?:the need for |any |employer |employment |immigration )*sponsorship|"
    r"(?:unable|able|not|cannot|can't) (?:currently )?(?:to )?(?:offer |provide )?sponsor(?:ship)?\b(?! (?:the|our|events))",
    re.IGNORECASE)
_NO = re.compile(r"\b(?:no|not|cannot|unable|without|never|nor|neither|unfortunately)\b|n't\b", re.IGNORECASE)
_LIMITED = re.compile(
    r"\b(?:every|all (?:roles|positions|candidates|countries)|any other country|where (?:applicable|possible|needed)|"
    r"if (?:applicable|eligible)|exceptional|certain|case[- ]by[- ]case|may (?:be|offer|provide)|"
    r"depending|for eligible|outside of|some)\b|\(not ", re.IGNORECASE)
_ASKING = re.compile(r"\b(?:require|requiring|need|needing|future)\b", re.IGNORECASE)
_QUESTION = re.compile(r"(?:do|does|will|would|are|is|can|have)\b", re.IGNORECASE)
_BLOCK_TAG = re.compile(r"</?(?:p|br|li|ul|ol|div|h\d)\b[^>]*>", re.IGNORECASE)
_CLAUSE = re.compile(r"(?<=[.!?])\s+|\n+|[•✅📍💰✈🏠📚]|\b(?:but|however|although)\b", re.IGNORECASE)


def visa_sponsorship(description: str | None) -> str | None:
    if not description or not re.search(MENTIONS, description, re.IGNORECASE):
        return None
    text = re.sub(r"<[^>]+>", " ", _BLOCK_TAG.sub("\n", unescape(description))).replace("’", "'")
    found = set()
    for clause in _CLAUSE.split(text):
        clause = " ".join((clause or "").split())
        if clause.endswith("?") and _QUESTION.match(clause):  # an application question, not an offer
            continue
        for m in _TOPIC.finditer(clause):
            near = clause[max(0, m.start() - 70):m.end() + 40]
            if _LIMITED.search(clause[max(0, m.start() - 70):m.end() + 80]):
                found.add("some")
            elif _NO.search(near):
                found.add("no")
            elif not _ASKING.search(m.group()) and not re.search(r"\bif you (?:need|require)\b", near, re.IGNORECASE):
                found.add("yes")
    if not found:
        return None
    return found.pop() if len(found) == 1 else "some"
