"""Turn a typed query into filters plus the text that is really about the job.

"backend internships in Berlin" -> level=intern, place=berlin, text="backend"

Embeddings and the cross-encoder treat "remote", "internship" or "Berlin" as just more words, so without this
a Staff role in London can outrank a Berlin internship. Everything here is rule-based: fast, free, testable.
"""
import re
from dataclasses import dataclass, field

from sqlalchemy import and_, func, not_, or_

from app.models import Job
from app.skills import _AMBIGUOUS, ALIASES, VOCAB, normalize

# Job titles, in the languages of our sources. \m and \M are Postgres word boundaries.
INTERN_TITLE = (r"\m(interns?|internships?|working students?|trainee(ship)?s?|prakti[ck]\w*|werkstudent\w*|"
                r"stagiaire?s?|stageplek|alternan\w*|placement student)\M|(?<!-)\mstage\M")
SENIOR_TITLE = r"\m(senior|snr|sr|staff|principal|lead|head|director|chief)\M"
JUNIOR_TITLE = r"\m(junior|jr|graduate)\M"
# Titles that say the job is for people starting out. Used to put these first, not to hide the others.
ENTRY_TITLE = re.compile(
    r"\b(?:junior|jr|graduates?|new grads?|freshers?|early[- ]career|entry[- ]level|campus hire|absolvent\w*|"
    r"berufseinsteiger\w*|associate (?:software|data|product|qa|engineer|developer|consultant|analyst))\b", re.IGNORECASE)
_NOT_ENTRY = re.compile(  # people who hire or manage graduates, and jobs above entry level
    r"\b(?:recruit\w*|talent|manager|partnerships?|senior|snr|sr|staff|principal|lead|head|director|chief)\b",
    re.IGNORECASE)

_LEVELS = {
    "intern": r"interns?|internships?|working students?|werkstudent|praktikum|traineeships?|trainees?",
    "junior": r"junior|jr|entry[- ]level|new grad(?:uate)?s?|graduates?|freshers?|early[- ]career",
    "senior": r"senior|snr|sr",
}
_REMOTE = r"remote(?:ly)?|work(?:ing)? from home|wfh|home ?office"
_NOT_REMOTE = r"(?:not|non|no)[- ]remote|on-?site"
_VISA = (r"(?:with |offer(?:s|ing)? |provid(?:es|ing) )?(?:a )?(?:work )?visa (?:sponsor(?:ship|ed|ing|s)?|support|assistance)|"
         r"(?:that |who |which )?(?:can |will )?sponsor(?:s|ing|ed)? (?:(?:a|my|work|the) )*visas?|"
         r"(?:with|offer(?:s|ing)?|provid(?:es|ing)) (?:a |work )?(?:sponsorship|visas?)")
_NO_VISA = rf"(?:no|without|(?:do not|don'?t|not) need(?:ing)?)(?: any| a)? (?:{_VISA}|visas?|sponsorship)(?: needed| required)?"
_FILLER = set("""a an any all the some me my i i'm am is are please can you find show get give list search looking want
need for of with that new latest good best job jobs role roles position positions opening openings vacancy vacancies
opportunity opportunities listing listings work career careers in near at around based""".split())


@dataclass(frozen=True)
class Place:
    names: tuple[str, ...]      # spellings to look for in the job's location
    host: str = ""              # job boards for one country often leave the country out of the location


# Places with several spellings, countries, and places people ask for that our sources may not cover.
_PLACES = [
    Place(("new zealand", "nz", "aotearoa")), Place(("australia",)),
    Place(("united kingdom", "uk", "england", "scotland", "wales", "great britain"), "arbeitnow.co.uk"),
    Place(("france",), "arbeitnow.fr"),
    Place(("netherlands", "the netherlands", "nederland", "holland"), "arbeitnow.nl"),
    Place(("switzerland", "schweiz", "suisse"), "arbeitnow.ch"),
    Place(("munich", "münchen")), Place(("cologne", "köln")), Place(("zurich", "zürich")),
    Place(("geneva", "genève", "genf")), Place(("the hague", "den haag")), Place(("dusseldorf", "düsseldorf")),
    Place(("nuremberg", "nürnberg")), Place(("frankfurt", "frankfurt am main")), Place(("vienna", "wien")),
    Place(("usa", "united states", "us")), Place(("india",)), Place(("bangalore", "bengaluru")),
    Place(("mumbai",)), Place(("delhi", "new delhi")), Place(("hyderabad",)), Place(("pune",)), Place(("chennai",)),
]
_GERMAN_CITIES = ("berlin", "munich", "münchen", "hamburg", "cologne", "köln", "frankfurt", "stuttgart", "düsseldorf",
                  "dusseldorf", "leipzig", "dresden", "hannover", "nürnberg", "heidelberg", "bremen", "bonn", "aachen")
_GERMANY = ("germany", "deutschland")
PLACES: dict[str, Place] = {name: place for place in _PLACES for name in place.names if name != "us"}
PLACES |= {name: Place(_GERMANY + _GERMAN_CITIES) for name in _GERMANY}

# Location values that are not places, or that are also everyday words in a query.
_NOT_PLACES = {"remote", "remote job", "homeoffice", "home office", "worldwide", "hybrid", "nice", "reading", "bath"}


@dataclass
class Intent:
    text: str                                   # what to rank by
    level: str | None = None
    remote: bool = False
    visa: bool = False                          # only jobs that offer visa sponsorship
    place: str | None = None
    place_info: Place | None = None
    skills: dict[str, str] = field(default_factory=dict)  # canonical name -> as typed


def _word(pattern: str) -> str:
    return rf"(?<![\w+#-])(?:{pattern})(?![\w+#])"


def _find_place(q: str, known: dict[str, int]) -> tuple[str, Place] | None:
    """known: lower-cased location parts from the job index, with how many jobs use them."""
    for name in sorted({*known, *PLACES}, key=len, reverse=True):
        if name in _NOT_PLACES or len(name) < 2 or name not in q:
            continue
        after_preposition = re.search(rf"\b(?:in|near|around|at)\s+{re.escape(name)}(?!\w)", q)
        # Without "in", a rare location could just be an ordinary word
        if after_preposition or ((name in PLACES or known.get(name, 0) >= 5) and re.search(_word(re.escape(name)), q)):
            return name, PLACES.get(name) or Place((name,))
    return None


def _find_skills(q: str) -> dict[str, str]:
    found = {}
    for term in sorted([*VOCAB, *ALIASES], key=len, reverse=True):
        if term not in _AMBIGUOUS and re.search(_word(re.escape(term)), q):
            found.setdefault(normalize(term), term)
            q = re.sub(_word(re.escape(term)), " ", q)  # so "react.js" doesn't also count as "js"
    return found


def clean_place(location: str) -> str:
    """"Berlin, Germany" -> "berlin"; "Remote" -> "" because it isn't a place."""
    name = location.split(",")[0].strip().lower()
    return "" if name in _NOT_PLACES - {"nice", "reading", "bath"} else name


def parse_query(query: str, known_places: dict[str, int] | None = None) -> Intent:
    q = " ".join(query.lower().split())
    intent = Intent(text=query)
    if re.search(_word(_NOT_REMOTE), q):
        q = re.sub(_word(_NOT_REMOTE), " ", q)
    elif re.search(_word(_REMOTE), q):
        intent.remote, q = True, re.sub(_word(_REMOTE), " ", q)

    if re.search(_word(_NO_VISA), q):  # they don't need it, so it isn't a requirement
        q = re.sub(_word(_NO_VISA), " ", q)
    elif re.search(_word(_VISA), q):
        intent.visa, q = True, re.sub(_word(_VISA), " ", q)

    for level, pattern in _LEVELS.items():
        if re.search(_word(pattern), q):
            intent.level = level
            if level == "intern":  # the title filter covers it; junior/senior still help the ranking
                q = re.sub(_word(pattern), " ", q)
            break

    if hit := _find_place(q, known_places or {}):
        intent.place, intent.place_info = hit
        q = re.sub(rf"(?<!\w){re.escape(hit[0])}(?!\w)", " ", q)

    intent.skills = _find_skills(q)
    words = [w for w in re.split(r"[\s,;:!?]+", q) if w and w.strip(".'\"") not in _FILLER]
    intent.text = " ".join(words) or query
    return intent


def _location_filter(place: Place):
    names = "|".join(re.escape(n) for n in place.names)
    by_name = Job.location.op("~*")(rf"(?<!\w)({names})(?!\w)")
    return or_(by_name, Job.url.contains(f"{place.host}/")) if place.host else by_name


def _skill_filter(canonical: str, typed: str):
    listed = Job.required_skills.contains([canonical])
    if re.search(r"[+#]", typed):  # full-text search reduces "c++" and "c#" to "c"
        return listed
    return or_(listed, Job.tsv.op("@@")(func.phraseto_tsquery("english", typed)))


_INTERNSHIP = re.compile(re.sub(r"\\[mM]", r"\\b", INTERN_TITLE), re.IGNORECASE)


def is_internship(title: str) -> bool:
    return bool(_INTERNSHIP.search(title))


def is_entry_level(title: str) -> bool:
    return bool(ENTRY_TITLE.search(title)) and not _NOT_ENTRY.search(title)


def build_filters(intent: Intent, sponsoring: list[int] | None = None) -> dict[str, object]:
    """One SQL condition per thing the user asked for, keyed by how to describe it to them.
    sponsoring: IDs of the jobs that offer visa sponsorship."""
    filters = {}
    if intent.visa:
        filters["visa sponsorship"] = Job.id.in_(sponsoring or [])
    if intent.remote:
        filters["remote"] = Job.remote.is_(True)
    if intent.level == "intern":
        filters["internship"] = Job.title.op("~*")(INTERN_TITLE)
    elif intent.level == "junior":
        filters["junior level"] = not_(Job.title.op("~*")(SENIOR_TITLE))
    elif intent.level == "senior":
        filters["senior level"] = not_(Job.title.op("~*")(f"{INTERN_TITLE}|{JUNIOR_TITLE}"))
    if intent.place_info:
        filters[f"in {intent.place.title()}"] = _location_filter(intent.place_info)
    if intent.skills:
        filters[" + ".join(intent.skills)] = and_(*[_skill_filter(c, t) for c, t in intent.skills.items()])
    return filters
