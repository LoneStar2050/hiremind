"""Business logic shared by the REST API and the agent's tools."""
import asyncio
import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import cache_get, cache_set, invalidate_user
from app.config import settings
from app.extraction import extract_job
from app.models import Application, Interaction, Job, UserProfile
from app.rag import answer_fit
from app.schools import check_jobs, lists_school
from app.search.hybrid import find_jobs, hybrid_search, with_preferred
from app.search.intent import INTERN_TITLE, clean_place, is_entry_level
from app.search.rerank import rerank
from app.skills import skill_gap
from app.tailor import tailor_resume
from app.visa import visa_sponsorship


class NotFound(Exception):
    pass


class MissingResume(Exception):
    pass


async def get_profile(session: AsyncSession, user_id: uuid.UUID) -> UserProfile | None:
    return await session.get(UserProfile, user_id)


def default_query(profile: UserProfile | None) -> str:
    """Used when the user just asks for 'jobs for me' with no search text."""
    if not profile:
        return ""
    prefs = profile.preferences or {}
    parts = [str(prefs.get("target_role", ""))] + list(profile.skills or [])[:12]
    return " ".join(p for p in parts if p).strip()


# Job boards that let us show their listings as long as we credit them
CREDITED_SOURCES = {"jobicy": "Jobicy", "remotive": "Remotive"}


def short_location(location: str | None, most: int = 3) -> str | None:
    """Remote jobs can be open to dozens of countries: name a few and count the rest."""
    places = [p.strip() for p in (location or "").split(",")]
    if len(places) <= most + 2 or ";" in (location or ""):
        return location
    return f"{', '.join(places[:most])} + {len(places) - most} more"


LISTED_UP, UNLISTED_DOWN = 15, 5  # places. Few forms list any one school, so those move further


def school_friendly_first(ranked: list, schools: dict[int, dict]) -> list:
    """Move jobs whose application form lists the person's school up, and jobs that insist on a school but don't list
    theirs down a little."""
    def place(item):
        position, school = item[0], schools.get(item[1][0].job.id) or {}
        if school.get("status") == "listed":
            return position - LISTED_UP - 0.5
        if school.get("status") == "not_listed" and school["required"]:
            return position + UNLISTED_DOWN + 0.5
        return position
    return [r for _, r in sorted(enumerate(ranked), key=place)]


async def search_for_user(session: AsyncSession, user_id: uuid.UUID, query: str = "", limit: int = 20,
                          remote_only: bool = False, location: str = "", visa_only: bool = False,
                          internships_only: bool = False) -> dict:
    """location is for callers that already know the place; a place typed inside the query works too."""
    profile = await get_profile(session, user_id)
    typed = (query or "").strip()
    place = clean_place(location)
    if place and place not in typed.lower():
        typed = f"{typed or default_query(profile) or 'jobs'} in {place}"
    if visa_only and not typed:
        typed = default_query(profile) or "jobs"
    q = typed or default_query(profile) or ("internship" if internships_only else "")
    if not q:
        return {"search_id": None, "query": "", "results": [],
                "message": "Upload a resume or type a search query first."}

    cache_key = f"search:v3:{user_id}:{hashlib.sha1(f'{q}|{remote_only}|{visa_only}|{internships_only}|{limit}'.encode()).hexdigest()}"
    if cached := await cache_get(cache_key):
        return cached

    top_n, rank_by, message, junior = max(settings.rerank_candidates, limit), q, None, False
    always = [Job.title.op("~*")(INTERN_TITLE)] if internships_only else []
    prefer = await lists_school(session, profile)
    if typed:
        found = await find_jobs(session, typed, top_n=top_n, remote_only=remote_only, place=place,
                                visa=visa_only, always=always, prefer=prefer)
        candidates, rank_by = found.candidates, found.intent.text
        junior = found.intent.level == "junior"
        if found.dropped and candidates:
            message = f"No jobs matched everything, so these ignore: {', '.join(found.dropped)}."
    else:  # a list of profile skills, not requirements every job must meet
        candidates = await hybrid_search(session, q, top_n=top_n, remote_only=remote_only, extra_filters=always)
        if prefer is not None:
            candidates = await with_preferred(session, candidates, q, remote_only, always, prefer)
    ranked = await asyncio.to_thread(rerank, rank_by, candidates, profile)
    if junior:  # titles that say entry level first; the order within each group stays
        ranked.sort(key=lambda r: not is_entry_level(r[0].job.title))
    schools = await check_jobs(session, profile, [r[0].job for r in ranked])
    ranked = school_friendly_first(ranked, schools)[:limit]

    search_id = uuid.uuid4().hex
    results = []
    for pos, (cand, score, feats) in enumerate(ranked):
        job = cand.job
        gap = skill_gap(profile.skills if profile else [], job.required_skills or job.tags or [])
        results.append({
            "job_id": job.id, "title": job.title, "company": job.company,
            "location": short_location(job.location), "via": CREDITED_SOURCES.get(job.source),
            "remote": job.remote, "visa": visa_sponsorship(job.description), "school": schools.get(job.id),
            "url": job.url, "score": round(score, 4),
            "matched_skills": gap["matched"][:8], "missing_skills": gap["missing"][:8],
            "snippet": (job.description or "")[:240],
        })
        session.add(Interaction(user_id=user_id, job_id=job.id, search_id=search_id, query=q,
                                event="impression", position=pos, features=feats))
    await session.commit()

    out = {"search_id": search_id, "query": q, "results": results}
    if message:
        out["message"] = message
    await cache_set(cache_key, out, ttl=600)
    return out


async def record_event(session: AsyncSession, user_id: uuid.UUID, job_id: int, search_id: str, event: str):
    session.add(Interaction(user_id=user_id, job_id=job_id, search_id=search_id, event=event))
    await session.commit()


async def _get_job(session: AsyncSession, job_id: int) -> Job:
    job = await session.get(Job, job_id)
    if not job:
        raise NotFound(f"job {job_id} not found")
    return job


async def ensure_job_skills(session: AsyncSession, job: Job) -> list[str]:
    """Jobs ingested without LLM extraction get their skills extracted lazily, the first time someone asks."""
    if not job.required_skills:
        jp = await extract_job(f"{job.title}\n{job.description}")
        job.required_skills = jp.required_skills + jp.nice_to_have_skills
        await session.commit()
    return job.required_skills


async def job_skill_gap(session: AsyncSession, user_id: uuid.UUID, job_id: int) -> dict:
    job = await _get_job(session, job_id)
    profile = await get_profile(session, user_id)
    job_skills = await ensure_job_skills(session, job)
    return {"job_id": job.id, "title": job.title, "company": job.company,
            **skill_gap(profile.skills if profile else [], job_skills)}


async def fit_answer(session: AsyncSession, user_id: uuid.UUID, job_id: int, question: str) -> dict:
    job = await _get_job(session, job_id)
    profile = await get_profile(session, user_id)
    if not profile or not profile.resume_text:
        return {"answer": "Please upload your resume first so I can compare it with this job.", "sources": []}
    return await answer_fit(question, job, profile.resume_text)


async def job_details(session: AsyncSession, user_id: uuid.UUID, job_id: int) -> dict:
    """Everything the UI needs for the job detail view, incl. skill gap and application status."""
    job = await _get_job(session, job_id)
    profile = await get_profile(session, user_id)
    gap = skill_gap(profile.skills if profile else [], job.required_skills or job.tags or [])
    app_row = await session.scalar(select(Application).where(Application.user_id == user_id,
                                                             Application.job_id == job_id))
    school = (await check_jobs(session, profile, [job])).get(job_id)
    return {"job_id": job.id, "title": job.title, "company": job.company, "location": job.location, "school": school,
            "remote": job.remote, "visa": visa_sponsorship(job.description), "url": job.url, "source": job.source,
            "via": CREDITED_SOURCES.get(job.source), "description": job.description or "",
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
            "is_active": job.is_active, "application_status": app_row.status if app_row else None, **gap}


async def tailoring_for_job(session: AsyncSession, user_id: uuid.UUID, job_id: int,
                            refresh: bool = False) -> dict:
    """AI suggestions to tailor the user's resume to one job. Cached per (user, job, resume version)."""
    job = await _get_job(session, job_id)
    profile = await get_profile(session, user_id)
    if not profile or not profile.resume_text:
        raise MissingResume("Please upload your resume first so I can tailor it to this job.")
    if not job.required_skills:
        await ensure_job_skills(session, job)
    resume_hash = hashlib.sha1(profile.resume_text.encode()).hexdigest()[:12]
    key = f"tailor:v2:{user_id}:{job_id}:{resume_hash}"
    if not refresh and (cached := await cache_get(key)):
        return cached
    result = (await tailor_resume(job, profile.resume_text)).model_dump()
    result.update(job_id=job.id, title=job.title, company=job.company)
    await cache_set(key, result, ttl=7 * 24 * 3600)
    return result


async def upsert_application(session: AsyncSession, user_id: uuid.UUID, job_id: int,
                             status: str, notes: str = "") -> dict:
    await _get_job(session, job_id)
    app_row = await session.scalar(select(Application).where(Application.user_id == user_id,
                                                             Application.job_id == job_id))
    if app_row is None:
        app_row = Application(user_id=user_id, job_id=job_id)
        session.add(app_row)
    app_row.status = status
    if notes:
        app_row.notes = notes
    if status == "applied":  # strongest training signal for the ranker
        session.add(Interaction(user_id=user_id, job_id=job_id, search_id="tracker", event="apply"))
    await session.commit()
    return {"job_id": job_id, "status": status, "notes": app_row.notes}


async def list_applications(session: AsyncSession, user_id: uuid.UUID) -> list[dict]:
    rows = (await session.execute(
        select(Application, Job).join(Job, Job.id == Application.job_id)
        .where(Application.user_id == user_id).order_by(Application.updated_at.desc())
    )).all()
    return [{"job_id": j.id, "title": j.title, "company": j.company, "status": a.status,
             "notes": a.notes, "updated_at": a.updated_at.isoformat(), "url": j.url} for a, j in rows]


async def save_preference(session: AsyncSession, user_id: uuid.UUID, key: str, value: str) -> dict:
    return await save_preferences(session, user_id, {key: value})


async def save_preferences(session: AsyncSession, user_id: uuid.UUID, changes: dict[str, str]) -> dict:
    profile = await get_profile(session, user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id, skills=[], parsed={}, preferences={})
        session.add(profile)
    profile.preferences = {**(profile.preferences or {}), **changes}  # reassign so SQLAlchemy sees the change
    await session.commit()
    await invalidate_user(user_id)
    return profile.preferences


async def profile_memory_text(session: AsyncSession, user_id: uuid.UUID) -> str:
    """Long-term memory injected into the agent's system prompt on every turn."""
    profile = await get_profile(session, user_id)
    if not profile or not profile.skills:
        mem = "No resume uploaded yet. Job search still works without one; skill gaps, fit and tailoring need it."
    else:
        mem = (f"Skills: {', '.join(profile.skills[:40])}\n"
               f"Experience: {profile.years_experience or 0} years\n"
               f"Summary: {(profile.parsed or {}).get('summary', '')}")
    if profile and profile.preferences:
        mem += "\nPreferences: " + "; ".join(f"{k}={v}" for k, v in profile.preferences.items() if v)
    apps = (await list_applications(session, user_id))[:10]
    if apps:
        mem += "\nRecent applications: " + "; ".join(
            f"#{a['job_id']} {a['title']} @ {a['company']} ({a['status']})" for a in apps)
    return mem
