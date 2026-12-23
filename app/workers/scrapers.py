"""Job sources. Each scraper returns a list of Posting objects.

All of these are free public JSON APIs. Before adding any site, read its terms of service / robots.txt,
keep request rates low, and prefer official APIs or feeds over scraping HTML. SEEK, Indeed and LinkedIn don't allow
scraping. One scraper must only return postings with one `source`.
"""
import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import unescape

import httpx
from bs4 import BeautifulSoup

from app.search.intent import is_internship
from app.workers import companies
from app.workers.regions import locate, our_countries_first

log = logging.getLogger(__name__)


@dataclass
class Posting:
    source: str
    source_id: str
    title: str
    company: str | None
    location: str | None
    remote: bool
    url: str
    description: str
    tags: list[str] = field(default_factory=list)
    posted_at: datetime | None = None


def clean_html(html: str) -> str:
    return BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)


async def arbeitnow(client: httpx.AsyncClient, pages: int = 3) -> list[Posting]:
    out = []
    for page in range(1, pages + 1):
        r = await client.get("https://www.arbeitnow.com/api/job-board-api", params={"page": page})
        r.raise_for_status()
        for j in r.json().get("data", []):
            out.append(Posting(
                source="arbeitnow", source_id=j["slug"], title=j["title"], company=j.get("company_name"),
                location=j.get("location"), remote=bool(j.get("remote")), url=j["url"],
                description=clean_html(j.get("description", "")), tags=j.get("tags") or [],
                posted_at=datetime.fromtimestamp(j["created_at"], tz=timezone.utc) if j.get("created_at") else None,
            ))
    return out


async def remotive(client: httpx.AsyncClient) -> list[Posting]:
    # Remotive asks clients not to call this more than a few times a day.
    r = await client.get("https://remotive.com/api/remote-jobs", params={"category": "software-dev", "limit": 300})
    r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        posted = None
        if j.get("publication_date"):
            posted = datetime.fromisoformat(j["publication_date"]).replace(tzinfo=timezone.utc)
        out.append(Posting(
            source="remotive", source_id=str(j["id"]), title=j["title"], company=j.get("company_name"),
            location=j.get("candidate_required_location"), remote=True, url=j["url"],
            description=clean_html(j.get("description", "")), tags=j.get("tags") or [], posted_at=posted,
        ))
    return out


async def jobicy(client: httpx.AsyncClient) -> list[Posting]:
    """Remote jobs open to people in our regions. Jobicy allows reuse if it is credited and linked to."""
    out = {}
    for geo in ("new-zealand", "australia", "india", "europe"):
        r = await client.get("https://jobicy.com/api/v2/remote-jobs", params={"count": 100, "geo": geo})
        if r.status_code == 404:  # Jobicy's way of saying there are no jobs for this region
            continue
        r.raise_for_status()
        for j in r.json().get("jobs", []):
            out[str(j["id"])] = Posting(
                source="jobicy", source_id=str(j["id"]), title=unescape(j["jobTitle"]),
                company=unescape(j.get("companyName") or ""), location=our_countries_first(j.get("jobGeo") or ""),
                remote=True, url=j["url"], description=clean_html(j.get("jobDescription", "")),
                tags=[unescape(t) for t in j.get("jobIndustry") or []], posted_at=_when(j.get("pubDate")),
            )
    return list(out.values())


# ---------- company job boards ----------
_REMOTE = re.compile(r"\bremote\b", re.IGNORECASE)
_NOT_A_JOB = re.compile(r"expressions? of interest|talent (pool|community|network)|pitch us|general application",
                        re.IGNORECASE)


def _when(value) -> datetime | None:
    try:
        if isinstance(value, (int, float)):  # milliseconds
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


async def _json(client: httpx.AsyncClient, url: str, **params):
    r = await client.get(url, params=params or None)
    r.raise_for_status()
    return r.json()


def _wanted(board: str, title: str) -> bool:
    return board not in companies.INTERNSHIPS_ONLY or is_internship(title)


async def _all_boards(client, source: str, boards: dict[str, str], fetch) -> list[Posting]:
    """Read every company's board, a few at a time. One broken board must not lose the others."""
    limit = asyncio.Semaphore(4)

    async def one(board: str, company: str) -> list[Posting]:
        async with limit:
            try:
                return [p for p in await fetch(client, board, company) if _wanted(board, p.title)]
            except Exception as e:  # noqa: BLE001
                log.warning("%s board %s failed: %s: %s", source, board, type(e).__name__, e)
                return []

    results = await asyncio.gather(*(one(b, c) for b, c in boards.items()))
    if boards and not any(results):
        raise RuntimeError(f"every {source} board failed or was empty")
    return [p for postings in results for p in postings if not _NOT_A_JOB.search(p.title)]


async def greenhouse(client: httpx.AsyncClient) -> list[Posting]:
    async def fetch(client, board, company):
        data = await _json(client, f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", content="true")
        return [Posting(
            source="greenhouse", source_id=f"{board}:{j['id']}", title=j["title"].strip(), company=company,
            location=where, remote=bool(_REMOTE.search(j["location"]["name"])), url=j["absolute_url"],
            description=clean_html(unescape(j.get("content") or "")),  # the HTML arrives escaped
            posted_at=_when(j.get("first_published") or j.get("updated_at")),
        ) for j in data["jobs"] if (where := locate((j.get("location") or {}).get("name")))]
    return await _all_boards(client, "greenhouse", companies.GREENHOUSE, fetch)


async def lever(client: httpx.AsyncClient) -> list[Posting]:
    async def fetch(client, board, company):
        out = []
        for j in await _json(client, f"https://api.lever.co/v0/postings/{board}", mode="json"):
            cat = j.get("categories") or {}
            where = locate("; ".join(cat.get("allLocations") or [cat.get("location") or ""]))
            if not where:
                continue
            lists = " ".join(f"{x.get('text', '')} {clean_html(x.get('content', ''))}" for x in j.get("lists") or [])
            out.append(Posting(
                source="lever", source_id=f"{board}:{j['id']}", title=j["text"].strip(), company=company,
                location=where, remote=j.get("workplaceType") == "remote", url=j["hostedUrl"],
                description=" ".join(f"{j.get('descriptionPlain', '')} {lists} {j.get('additionalPlain', '')}".split()),
                posted_at=_when(j.get("createdAt")),
            ))
        return out
    return await _all_boards(client, "lever", companies.LEVER, fetch)


async def ashby(client: httpx.AsyncClient) -> list[Posting]:
    async def fetch(client, board, company):
        out = []
        for j in (await _json(client, f"https://api.ashbyhq.com/posting-api/job-board/{board}"))["jobs"]:
            places = [j.get("location") or "", *(x.get("location") or "" for x in j.get("secondaryLocations") or [])]
            where = locate("; ".join(places))
            if not where or not j.get("isListed", True):
                continue
            kind = j.get("workplaceType")
            out.append(Posting(
                source="ashby", source_id=f"{board}:{j['id']}", title=j["title"].strip(), company=company,
                location=where, remote=kind == "Remote" if kind else bool(j.get("isRemote")), url=j["jobUrl"],
                description=" ".join((j.get("descriptionPlain") or "").split()), posted_at=_when(j.get("publishedAt")),
            ))
        return out
    return await _all_boards(client, "ashby", companies.ASHBY, fetch)


async def smartrecruiters(client: httpx.AsyncClient) -> list[Posting]:
    async def fetch(client, board, company):
        base, found, offset = f"https://api.smartrecruiters.com/v1/companies/{board}/postings", [], 0
        # Searching for "intern" keeps Bosch's 5,000 jobs to a few requests
        search = {"q": "intern"} if board in companies.INTERNSHIPS_ONLY else {}
        while True:
            page = await _json(client, base, limit=100, offset=offset, **search)
            found += page["content"]
            offset += 100
            if offset >= page["totalFound"] or not page["content"]:
                break
        out = []
        for j in found:
            loc = j.get("location") or {}
            where = locate(loc.get("fullLocation") or f"{loc.get('city', '')}, {loc.get('country', '')}")
            if not where or not _wanted(board, j["name"]):
                continue
            # The list has no descriptions, so each job we keep needs its own request
            sections = ((await _json(client, f"{base}/{j['id']}")).get("jobAd") or {}).get("sections") or {}
            out.append(Posting(
                source="smartrecruiters", source_id=f"{board}:{j['id']}", title=j["name"].strip(), company=company,
                location=where, remote=bool(loc.get("remote")) and not loc.get("hybrid"),
                url=f"https://jobs.smartrecruiters.com/{board}/{j['id']}",
                description=" ".join(clean_html((x or {}).get("text") or "") for x in sections.values()),
                posted_at=_when(j.get("releasedDate")),
            ))
        return out
    return await _all_boards(client, "smartrecruiters", companies.SMARTRECRUITERS, fetch)


async def workable(client: httpx.AsyncClient) -> list[Posting]:
    async def fetch(client, board, company):
        data = await _json(client, f"https://apply.workable.com/api/v1/widget/accounts/{board}", details="true")
        return [Posting(
            source="workable", source_id=f"{board}:{j['shortcode']}", title=j["title"].strip(), company=company,
            location=where, remote=bool(j.get("telecommuting")), url=j["url"],
            description=clean_html(j.get("description") or ""), posted_at=_when(j.get("published_on")),
        ) for j in data["jobs"] if (where := locate(f"{j.get('city') or ''}, {j.get('country') or ''}".strip(", ")))]
    return await _all_boards(client, "workable", companies.WORKABLE, fetch)


# Company boards first: that's where most New Zealand jobs come from
SCRAPERS = [ashby, greenhouse, smartrecruiters, lever, workable, jobicy, arbeitnow, remotive]
