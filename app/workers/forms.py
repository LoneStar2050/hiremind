"""Collects what Greenhouse application forms ask about school: each company's list of schools, and whether each job
asks for one. Only new jobs and old answers are fetched. See app/schools.py."""
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert

from app.models import Job, JobForm, SchoolList
from app.workers.companies import GREENHOUSE

log = logging.getLogger(__name__)
API = "https://boards-api.greenhouse.io/v1/boards"
LISTS_EVERY, FORMS_EVERY = timedelta(days=7), timedelta(days=30)

# "What college/university do you attend?", but not "... what is your expected graduation date?"
_PLACE = r"(university|college|school|institution)"
_ASKS_SCHOOL = re.compile(rf"\b(what|which|name of|select)\b.{{0,30}}\b{_PLACE}\b(?!['’]s)"
                          rf"|^\W*{_PLACE}(\W+({_PLACE}|name|or))*\W*$", re.IGNORECASE)
_ASKS_ELSE = re.compile(r"\b(date|year|when|degree|major|gpa|grade|high school|certificate|currently enrolled)\b", re.IGNORECASE)

_IS_SCHOOL = re.compile(r"universi|college|institut|school|academy|\bI+T\b|\bNIT\b|polytech", re.IGNORECASE)


def read_form(job: dict) -> dict:
    """What a job's form asks: asks = "list" (pick a school), "text" (type it) or "no"."""
    education = job.get("education") or ""
    if education in ("education_required", "education_optional"):
        return {"asks": "list", "required": education == "education_required", "options": None}
    for q in job.get("questions") or []:
        if not _ASKS_SCHOOL.search(q.get("label") or "") or _ASKS_ELSE.search(q["label"]):
            continue
        field = (q.get("fields") or [{}])[0]
        if field.get("type") in ("input_text", "textarea"):
            return {"asks": "text", "required": bool(q.get("required")), "options": None}
        if options := [str(v["label"]) for v in field.get("values") or []]:
            if sum(bool(_IS_SCHOOL.search(o)) for o in options) < len(options) / 2:
                continue  # the question mentions a school, but the answers are something else
            return {"asks": "list", "required": bool(q.get("required")), "options": options}
    return {"asks": "no", "required": False, "options": None}


async def _get(client: httpx.AsyncClient, limit: asyncio.Semaphore, path: str, **params) -> dict:
    for wait in (2, 10, None):
        async with limit:
            try:
                r = await client.get(f"{API}/{path}", params=params)
                if r.status_code != 429 and r.status_code < 500:
                    r.raise_for_status()
                    return r.json()
            except httpx.TransportError:
                if wait is None:
                    raise
        if wait is None:
            r.raise_for_status()
        await asyncio.sleep(wait)


async def fetch_schools(client, limit, board: str) -> list[str]:
    first = await _get(client, limit, f"{board}/education/schools", page=1)
    total, size = first["meta"]["total_count"], first["meta"]["per_page"]
    rest = await asyncio.gather(*(_get(client, limit, f"{board}/education/schools", page=p)
                                  for p in range(2, -(-total // size) + 1)))
    schools = [s["text"] for page in [first, *rest] for s in page["items"]]
    if len(schools) < total:  # part of a list would make a school look missing
        raise ValueError(f"got {len(schools)} of {total} schools")
    return schools


async def refresh_forms(Session, client: httpx.AsyncClient) -> dict:
    limit, now = asyncio.Semaphore(6), datetime.now(timezone.utc)
    done = {"school_lists": 0, "forms": 0, "forms_failed": 0}

    async with Session() as s:
        fresh = set(await s.scalars(select(SchoolList.board).where(SchoolList.checked_at > now - LISTS_EVERY)))
        todo = (await s.execute(
            select(Job.id, Job.source_id).outerjoin(JobForm, JobForm.job_id == Job.id)
            .where(Job.source == "greenhouse", Job.is_active.is_(True),
                   or_(JobForm.job_id.is_(None), JobForm.checked_at < now - FORMS_EVERY)))).all()

    for board in GREENHOUSE:
        if board in fresh:
            continue
        try:
            schools = await fetch_schools(client, limit, board)
        except Exception as e:  # noqa: BLE001  keep the old list; try again next time
            log.warning("school list of %s failed: %s: %s", board, type(e).__name__, e)
            continue
        async with Session() as s:
            row = {"schools": schools, "checked_at": now}
            await s.execute(insert(SchoolList).values(board=board, **row).on_conflict_do_update(
                index_elements=[SchoolList.board], set_=row))
            await s.commit()
        done["school_lists"] += 1

    async def one(job_id: int, source_id: str) -> dict | None:
        board, _, number = source_id.partition(":")
        try:
            return {"job_id": job_id, "checked_at": now,
                    **read_form(await _get(client, limit, f"{board}/jobs/{number}", questions="true"))}
        except Exception as e:  # noqa: BLE001  often a job that has just closed
            log.info("form of %s failed: %s", source_id, type(e).__name__)
            return None

    for start in range(0, len(todo), 100):
        rows = [r for r in await asyncio.gather(*(one(*t) for t in todo[start:start + 100])) if r]
        done["forms"] += len(rows)
        done["forms_failed"] += len(todo[start:start + 100]) - len(rows)
        if rows:
            async with Session() as s:
                stmt = insert(JobForm).values(rows)
                await s.execute(stmt.on_conflict_do_update(index_elements=[JobForm.job_id], set_={
                    c: stmt.excluded[c] for c in ("asks", "required", "options", "checked_at")}))
                await s.commit()
    log.info("application forms: %s", done)
    return done
