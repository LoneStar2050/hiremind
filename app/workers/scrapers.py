"""Job sources. Each scraper returns a list of Posting objects.

These two use free public JSON APIs. Before adding any site, read its terms of service / robots.txt,
keep request rates low, and prefer official APIs or feeds over scraping HTML.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup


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


SCRAPERS = [arbeitnow, remotive]
