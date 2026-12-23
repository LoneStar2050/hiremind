"""API tests. Need Postgres + Redis running (docker compose up -d db redis, or the CI services)."""
import asyncio
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from app import budget
from app.config import settings
from app.main import app

PASSWORD = "correct horse"


@pytest.fixture(scope="module")
def client():
    settings.invite_code, settings.max_accounts = "letmein", 10_000
    settings.rate_limit = settings.sign_in_rate_limit = "1000/minute"
    # 'with' runs startup/shutdown and keeps ONE event loop for all requests (like the real server)
    with TestClient(app) as c:
        yield c
    budget.require_user_for_ai(False)


@pytest.fixture
def person(client):
    """Signs a new person up; afterwards the client is signed in as them."""
    def sign_up(**changes):
        client.cookies.clear()
        body = {"email": f"{uuid.uuid4().hex}@example.com", "password": PASSWORD, "invite_code": "letmein"} | changes
        return client.post("/auth/signup", json=body)
    yield sign_up
    client.cookies.clear()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200, r.text
    assert r.json()["db"] == "ok"


def test_sign_up_sign_out_sign_in(client, person):
    me = person(email=f"Mixed.{uuid.uuid4().hex}@Example.com").json()
    assert client.get("/auth/me").json()["user_id"] == me["user_id"]
    old_cookie = dict(client.cookies)
    client.post("/auth/signout")
    assert client.get("/auth/me").status_code == 401
    client.cookies.update(old_cookie)  # a copied cookie stops working too
    assert client.get("/auth/me").status_code == 401
    client.cookies.clear()
    assert client.post("/auth/signin", json={"email": me["email"], "password": "wrong"}).status_code == 401
    assert client.post("/auth/signin", json={"email": "nobody@example.com", "password": "wrong"}).status_code == 401
    assert client.post("/auth/signin", json={"email": me["email"], "password": PASSWORD}).json() == me


def test_cookie_is_hidden_from_scripts_and_secure_over_https(client, person):
    assert "httponly" in person().headers["set-cookie"].lower()
    r = client.post("/auth/signup", headers={"x-forwarded-proto": "https"}, json={
        "email": f"{uuid.uuid4().hex}@example.com", "password": PASSWORD, "invite_code": "letmein"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_sign_up_needs_the_invite_code(client, person, monkeypatch):
    assert person(invite_code="guess").status_code == 403
    assert person(password="short").status_code == 422
    monkeypatch.setattr(settings, "invite_code", "")
    assert person(invite_code="").status_code == 403  # no code set means closed, not open


def test_existing_email_cannot_be_taken_over(client, person):
    email = person().json()["email"]
    assert person(email=email.upper(), password="another password").status_code == 409


def test_account_limit(client, person, monkeypatch):
    monkeypatch.setattr(settings, "max_accounts", 0)
    assert person().status_code == 403


def test_every_route_needs_sign_in(client):
    client.cookies.clear()
    public = {"/", "/health", "/auth/signup", "/auth/signin", "/auth/signout"}
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        if path in public:
            continue
        url = path.replace("{user_id}", str(uuid.uuid4())).replace("{job_id}", "1")
        for method in methods:
            assert client.request(method, url, json={}).status_code == 401, (method, path)
            checked += 1
    assert checked >= 10


def test_other_peoples_accounts_are_off_limits(client, person):
    victim = person().json()["user_id"]
    me = person().json()["user_id"]
    assert client.get(f"/users/{me}/applications").status_code == 200
    for path, methods in app.openapi()["paths"].items():
        if "{user_id}" in path:
            url = path.replace("{user_id}", victim).replace("{job_id}", "1")
            for method in methods:
                assert client.request(method, url, json={}).status_code == 403, (method, path)


def test_resume_must_be_pdf(client, person):
    uid = person().json()["user_id"]
    r = client.post(f"/users/{uid}/resume", files={"file": ("cv.txt", b"hello", "text/plain")})
    assert r.status_code == 400
    r = client.post(f"/users/{uid}/resume", files={"file": ("cv.pdf", b"%PDF-1.4 broken", "application/pdf")})
    assert r.status_code == 400 and "damaged" in r.json()["detail"]


def test_request_limit_is_per_person(client, person, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit", "3/day")
    person()
    assert [client.get("/auth/me").status_code for _ in range(4)] == [200, 200, 200, 429]
    person()  # someone else, same address
    assert client.get("/auth/me").status_code == 200


def test_password_guessing_is_limited(client, person, monkeypatch):
    email = person().json()["email"]
    monkeypatch.setattr(settings, "sign_in_rate_limit", "3/day")
    codes = [client.post("/auth/signin", json={"email": email, "password": "guess"}).status_code for _ in range(4)]
    assert codes[-1] == 429


# ---------------- AI budget ----------------
def _ask(client, user_id, times=1, tokens=(1000, 1000), fail=None):
    """Call a fake model through the real meter, all at the same time. Returns the results, errors included."""
    made = []

    class Fake(GenericFakeChatModel):
        def _generate(self, *args, **kwargs):
            made.append(1)
            if fail:
                raise fail
            return super()._generate(*args, **kwargs)

    async def run():
        budget.current_user.set(uuid.UUID(user_id) if user_id else None)
        usage = {"input_tokens": tokens[0], "output_tokens": tokens[1], "total_tokens": sum(tokens)}
        llm = Fake(messages=iter([AIMessage("hi", usage_metadata=usage) for _ in range(times)]),
                   callbacks=[budget.Meter("gpt-4o-mini")], disable_streaming=True)
        return await asyncio.gather(*[llm.ainvoke("hello") for _ in range(times)], return_exceptions=True)
    return client.portal.call(run), len(made)


def test_real_cost_is_charged(client, person):
    _ask(client, person().json()["user_id"])
    assert client.get("/auth/me").json()["ai_spent_usd"] == pytest.approx(0.00075, abs=1e-4)


def test_budget_cannot_be_passed_even_by_calls_at_once(client, person, monkeypatch):
    monkeypatch.setattr(settings, "ai_budget_usd", 0.01)
    uid = person().json()["user_id"]
    for _ in range(3):
        results, made = _ask(client, uid, times=10, tokens=(100, settings.ai_max_output_tokens))
        assert made == sum(not isinstance(r, Exception) for r in results)  # refused calls never reach the model
    assert made == 0 and all(isinstance(r, budget.BudgetExceeded) for r in results)
    assert 0.005 < client.get("/auth/me").json()["ai_spent_usd"] <= 0.01


def test_failed_calls(client, person):
    uid = person().json()["user_id"]
    refused = RuntimeError("429")
    refused.status_code = 429
    _ask(client, uid, fail=refused)
    assert client.get("/auth/me").json()["ai_spent_usd"] == 0
    _ask(client, uid, fail=TimeoutError())  # may have been billed
    assert client.get("/auth/me").json()["ai_spent_usd"] > 0


def test_ai_call_without_a_person_is_refused(client):
    results, made = _ask(client, None)
    assert isinstance(results[0], RuntimeError) and made == 0


def test_unknown_models_count_as_expensive():
    assert budget.cost("gpt-4o-mini-2024-07-18", 1_000_000, 1_000_000) == Decimal("0.75")
    assert budget.cost("something-new", 1_000_000, 0) == 10


# ---------------- protection ----------------
def test_large_requests_are_refused_before_sign_in(client):
    client.cookies.clear()
    assert client.post("/chat", content=b"x" * 100_000).status_code == 413
    chunks = (b"x" * 10_000 for _ in range(10))  # sent without a length
    assert client.post("/chat", content=chunks, headers={"content-type": "application/json"}).status_code in (400, 413)
    url = f"/users/{uuid.uuid4()}/resume"
    assert client.post(url, files={"file": ("cv.pdf", b"x" * (settings.max_resume_mb + 1) * 1024 ** 2)}).status_code == 413
    assert client.post(url, files={"file": ("cv.pdf", b"x" * 1024 ** 2)}).status_code == 401  # a normal size gets through


def test_nobody_can_lock_somebody_else_out(client, person, monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_ip", True)
    email = person().json()["email"]
    monkeypatch.setattr(settings, "sign_in_rate_limit", "3/day")

    def sign_in(password, address):
        return client.post("/auth/signin", json={"email": email, "password": password},
                           headers={"x-forwarded-for": address}).status_code
    attacker, owner = (str(uuid.uuid4()) for _ in range(2))
    assert [sign_in("guess", attacker) for _ in range(4)] == [401, 401, 401, 429]
    assert sign_in(PASSWORD, owner) == 200


def test_browser_protection_headers(client):
    for path in ("/", "/auth/me"):
        headers = client.get(path).headers
        assert headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in headers["content-security-policy"]


def test_pdf_that_takes_too_long(client, person, monkeypatch):
    from app import pdf_text
    monkeypatch.setattr(pdf_text, "TIMEOUT", 0.001)
    uid = person().json()["user_id"]
    r = client.post(f"/users/{uid}/resume", files={"file": ("cv.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code == 400


def test_saving_a_school(client, person):
    uid = person().json()["user_id"]
    assert client.put(f"/users/{uid}/school", json={"name": " MIT Manipal ", "other_names": "MAHE"}).status_code == 200
    profile = client.get(f"/users/{uid}/profile").json()
    assert profile["school"] == {"name": "MIT Manipal", "other_names": "MAHE"} and profile["has_resume"] is False
    client.put(f"/users/{uid}/school", json={"name": ""})
    assert client.get(f"/users/{uid}/profile").json()["school"]["name"] == ""


def test_internships_only_is_accepted(client, person):
    uid = person().json()["user_id"]
    r = client.get(f"/users/{uid}/jobs", params={"internships_only": True})
    assert r.status_code == 200 and r.json()["query"] == "internship"


def test_search_prefers_forms_that_list_the_school(client, person):
    """Needs real rows: the school lists, what each form asks, and jobs to rank."""
    from sqlalchemy import delete

    from app.db import SessionLocal
    from app.models import Job, JobForm, SchoolList
    boards = {"testlisted": ["Manipal University", "Other"], "testunlisted": ["Aalto University", "Other"]}

    async def add():
        async with SessionLocal() as s:
            for board, schools in boards.items():
                s.add(SchoolList(board=board, schools=schools))
                for n in range(1 if board == "testlisted" else 8):
                    job = Job(source="greenhouse", source_id=f"{board}:{n}", title="Zymurgy Intern", company=board, url="https://x.example",
                              location="Pune, India", description="Zymurgy work", content_hash="x", required_skills=["sql"],
                              embedding=[0.1] * settings.embedding_dim)
                    s.add(job)
                    await s.flush()
                    s.add(JobForm(job_id=job.id, asks="list", required=True))
            await s.commit()

    async def remove():
        async with SessionLocal() as s:
            await s.execute(delete(Job).where(Job.company.in_(boards)))
            await s.execute(delete(SchoolList).where(SchoolList.board.in_(boards)))
            await s.commit()
    client.portal.call(add)
    try:
        uid = person().json()["user_id"]
        client.put(f"/users/{uid}/school", json={"name": "Manipal Institute of Technology"})
        for q in ("zymurgy", ""):
            found = client.get(f"/users/{uid}/jobs", params={"q": q, "internships_only": True}).json()["results"]
            assert found[0]["school"] == {"status": "listed", "pick": "Manipal University", "required": True}
            assert found[1]["school"]["status"] == "not_listed" and found[1]["school"]["pick"] == "Other"
    finally:
        client.portal.call(remove)
