"""Is someone's school in the list on a job's application form?

Greenhouse publishes each company's list, so this is looked up, never guessed. Jobs from sources that don't publish
one get no answer. app/workers/forms.py collects the lists and what each form asks.
"""
import re
import time
import unicodedata

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, JobForm, SchoolList, UserProfile

# Names one school goes by, the most exact first. Separate universities with a similar name (Manipal University Jaipur,
# Sikkim Manipal University) are left out on purpose. Anyone can add other names for their own school on the site.
SAME_SCHOOL = [[
    "Manipal Institute of Technology", "Manipal Institute of Technology Manipal", "MIT Manipal",
    "Manipal Institute of Technology India", "Manipal Academy of Higher Education", "Manipal Academy of Higher Education Manipal", "MAHE", "MAHE Manipal",
    "Manipal University", "Manipal University Manipal", "Manipal",
]]
_OTHER_CAMPUS = re.compile(r"\b(jaipur|sikkim|dubai|nepal|malaysia|melaka|antigua)\b")
LISTS_TTL = 600  # seconds
_lists: dict[str, tuple[float, dict[str, str]]] = {}


def normalize(name: str) -> str:
    """"Manipal Institute of Technology (MIT), Manipal" -> "manipal institute of technology manipal" """
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    name = re.sub(r"\([^)]*\)", " ", name).replace("&", " and ")
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", name).split() if w != "the")


def index(schools: list[str]) -> dict[str, str]:
    return {key: s for s in reversed(schools) if (key := normalize(s))}


def school_of(profile: UserProfile | None) -> dict:
    """What they saved, or else a school we know that their education mentions."""
    if not profile:
        return {"name": "", "other_names": ""}
    saved = profile.preferences or {}
    if "school" in saved:
        return {"name": str(saved["school"]), "other_names": str(saved.get("school_other_names", ""))}
    for line in (profile.parsed or {}).get("education") or []:
        text = f" {normalize(str(line))} "
        if _OTHER_CAMPUS.search(text):
            continue
        for group in SAME_SCHOOL:
            for name in group:
                if " " in name and f" {normalize(name)} " in text:
                    return {"name": name, "other_names": ""}
    return {"name": "", "other_names": ""}


def names_of(school: dict) -> list[str]:
    """Every name to look for, normalized, the person's own words first."""
    typed = [n for n in map(normalize, [school["name"], *re.split(r"[,;\n]", school["other_names"])]) if n]
    known = [normalize(n) for group in SAME_SCHOOL for n in group
             if {normalize(g) for g in group} & set(typed)]
    return list(dict.fromkeys(typed + known))


def on_form(asks: str, required: bool, options: dict[str, str] | None, names: list[str]) -> dict | None:
    if not names:
        return None
    if asks in ("no", "text"):
        return {"status": "not_asked" if asks == "no" else "type_it"}
    if not options:
        return None
    if pick := next((options[n] for n in names if n in options), None):
        return {"status": "listed", "pick": pick, "required": required}
    others = [s for key, s in options.items() if re.match(r"other\b|not listed\b", key)]
    return {"status": "not_listed", "required": required, "pick": options.get("other") or (others[0] if len(others) == 1 else None),
            "others": len(others)}


async def _board_list(session: AsyncSession, board: str) -> dict[str, str]:
    if board not in _lists or time.monotonic() - _lists[board][0] > LISTS_TTL:
        schools = await session.scalar(select(SchoolList.schools).where(SchoolList.board == board))
        _lists[board] = (time.monotonic(), index(schools or []))
    return _lists[board][1]


async def lists_school(session: AsyncSession, profile: UserProfile | None):
    """An SQL filter for jobs whose form has the person's school in its list, or None if we know of none."""
    if not (names := names_of(school_of(profile))):
        return None
    boards = []
    for board in (await session.scalars(select(SchoolList.board))).all():
        schools = await _board_list(session, board)
        if any(n in schools for n in names):
            boards.append(board)
    if not boards:
        return None
    asks = select(JobForm.job_id).where(JobForm.asks == "list", JobForm.options.is_(None))
    return and_(Job.source == "greenhouse", func.split_part(Job.source_id, ":", 1).in_(boards), Job.id.in_(asks))


async def check_jobs(session: AsyncSession, profile: UserProfile | None, jobs: list[Job]) -> dict[int, dict]:
    """{job_id: answer} for the jobs we know about."""
    names = names_of(school_of(profile))
    if not names or not jobs:
        return {}
    forms = {f.job_id: f for f in await session.scalars(select(JobForm).where(JobForm.job_id.in_([j.id for j in jobs])))}
    out = {}
    for job in jobs:
        if not (form := forms.get(job.id)):
            continue
        options = None
        if form.asks == "list":
            options = index(form.options) if form.options else await _board_list(session, job.source_id.split(":")[0])
        if answer := on_form(form.asks, form.required, options, names):
            out[job.id] = answer
    return out
