"""Tools the LangGraph agent can call. user_id is passed in via the run config, never by the LLM."""
import json
import re
import uuid

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app import services
from app.db import SessionLocal
from app.visa import LABELS


def _uid(config: RunnableConfig) -> uuid.UUID:
    return uuid.UUID(config["configurable"]["user_id"])


def _dump(obj) -> str:
    return json.dumps(obj, default=str)[:6000]


# How our sources write "remote" in the location field, in English, German, Dutch and French
_SAYS_REMOTE = re.compile(r"remote( job)?|home ?office|work from home|werken op afstand|poste à distance|télétravail",
                          re.IGNORECASE)


def location_label(location: str | None, remote: bool) -> str:
    """The model copies this into its reply. A remote job's location is often just the company's city, so on
    its own it would look like an office job."""
    location = (location or "").strip()
    if not remote:
        return location or "Location not given"
    if not location or _SAYS_REMOTE.fullmatch(location):
        return "Remote"
    return location if _SAYS_REMOTE.search(location) else f"Remote ({location})"


@tool
async def search_jobs(query: str, config: RunnableConfig, location: str = "", remote_only: bool = False,
                      visa_sponsorship: bool = False) -> str:
    """Search live job postings, ranked for this user. Pass an empty query to get personalised recommendations
    based on the user's resume. Keep the level and skills the user asked for in the query
    (e.g. "python internship") and ALWAYS pass a city or country they mention as location (e.g. "Berlin").
    Set visa_sponsorship=True whenever the user needs a visa or sponsorship, and only then.
    These are applied as filters. If nothing meets them all, "message" says which were ignored. Returns job_id, title, company, location, matched and missing skills."""
    async with SessionLocal() as s:
        res = await services.search_for_user(s, _uid(config), query, limit=8, remote_only=remote_only,
                                             location=location, visa_only=visa_sponsorship)
    for r in res["results"]:
        r.pop("snippet", None)
        r.pop("school", None)
        r["location"] = location_label(r["location"], r["remote"])
        if via := r.pop("via"):  # these sources must be credited wherever their jobs are shown
            r["company"] = f"{r['company']} (via {via})"
        visa = LABELS.get(r.pop("visa"))
        if visa or visa_sponsorship:  # say it outright when they asked, or the model may imply there is sponsorship
            r["visa"] = visa or "Visa sponsorship not mentioned"
    return _dump(res)


@tool
async def get_my_profile(config: RunnableConfig) -> str:
    """Get the user's saved skills, experience, preferences and recent applications."""
    async with SessionLocal() as s:
        return await services.profile_memory_text(s, _uid(config))


@tool
async def analyze_skill_gap(job_id: int, config: RunnableConfig) -> str:
    """Compare the user's skills with a job's required skills. Returns matched skills, missing skills, coverage."""
    async with SessionLocal() as s:
        return _dump(await services.job_skill_gap(s, _uid(config), job_id))


@tool
async def explain_fit(job_id: int, question: str, config: RunnableConfig) -> str:
    """Answer a question about how the user fits a specific job (e.g. 'Why am I a good fit?'),
    grounded in the job post and the user's resume. Returns an answer with cited sources."""
    async with SessionLocal() as s:
        res = await services.fit_answer(s, _uid(config), job_id, question)
    return _dump({"answer": res["answer"], "sources": [f"{c['id']}: {c['text'][:150]}" for c in res["sources"]]})


@tool
async def tailor_resume_for_job(job_id: int, config: RunnableConfig) -> str:
    """Give concrete suggestions to tailor the user's resume to a specific job: match score, strengths, gaps,
    keywords to add, rewritten resume bullets and a tailored summary."""
    async with SessionLocal() as s:
        try:
            return _dump(await services.tailoring_for_job(s, _uid(config), job_id))
        except (services.NotFound, services.MissingResume) as e:
            return str(e)


@tool
async def track_application(job_id: int, status: str, config: RunnableConfig, notes: str = "") -> str:
    """Save or update an application. status must be one of: saved, applied, interview, offer, rejected."""
    if status not in {"saved", "applied", "interview", "offer", "rejected"}:
        return "Invalid status. Use: saved, applied, interview, offer, rejected."
    async with SessionLocal() as s:
        return _dump(await services.upsert_application(s, _uid(config), job_id, status, notes))


@tool
async def list_my_applications(config: RunnableConfig) -> str:
    """List all applications the user is tracking, newest first."""
    async with SessionLocal() as s:
        return _dump(await services.list_applications(s, _uid(config)))


@tool
async def save_preference(key: str, value: str, config: RunnableConfig) -> str:
    """Remember a job-search preference for future sessions, e.g. key='target_role' value='ML engineer',
    key='location' value='Bengaluru', key='remote' value='true'."""
    async with SessionLocal() as s:
        return _dump(await services.save_preference(s, _uid(config), key, value))


TOOLS = [search_jobs, get_my_profile, analyze_skill_gap, explain_fit, tailor_resume_for_job, track_application,
         list_my_applications, save_preference]
