"""FastAPI entry point. Run locally with:  uvicorn app.main:app --reload"""

import asyncio
import ipaddress
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from langchain_core.messages import HumanMessage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import accounts, budget, services
from app.budget import BudgetExceeded
from app.cache import invalidate_user, redis_client
from app.config import settings
from app.db import engine, get_session
from app.embeddings import aembed
from app.extraction import extract_resume
from app.limits import TooManyRequests, hit
from app.llm import text_of
from app.models import UserProfile
from app.pdf_text import UnreadablePdf, pdf_to_text
from app.protect import Protect
from app.resume_editor import EditRequest, edit_resume
from app.schemas import ApplicationIn, ApplyIn, ChatIn, EventIn, FitIn, SchoolIn, SignInIn, SignUpIn
from app.schools import school_of
from app.search.rerank import warm_up
from app.storage import save_resume

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("hiremind")
STATIC = Path(__file__).parent / "static"


async def preload_models() -> None:
    """Runs in the background, so the API can answer health checks while the models load."""
    try:
        start = time.perf_counter()
        await aembed(["warm up"])
        await asyncio.to_thread(warm_up)
        log.info("search models loaded in %.1fs", time.perf_counter() - start)
    except Exception as e:  # noqa: BLE001  the first search will try again
        log.warning("preloading models failed: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Chat memory (LangGraph checkpointer) lives in the same Postgres database.
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from app.agent.graph import build_graph

    async with AsyncPostgresSaver.from_conn_string(
        settings.checkpoint_db_url
    ) as checkpointer:
        await checkpointer.setup()
        if settings.openai_api_key or settings.google_api_key:
            app.state.graph = build_graph(checkpointer)
        else:
            app.state.graph = None
            log.warning(
                "No LLM API key set - chat is disabled (set OPENAI_API_KEY or GOOGLE_API_KEY)"
            )
        # keep a reference: asyncio may garbage-collect a task nobody holds
        app.state.preload = asyncio.create_task(preload_models()) if settings.preload_models else None
        budget.require_user_for_ai()
        log.info("HireMind started")
        yield
    await engine.dispose()


PUBLIC = {"/", "/health", "/auth/signup", "/auth/signin", "/auth/signout"}


async def guard(request: Request, session: AsyncSession = Depends(get_session)) -> None:
    """Runs before every route. Anything not in PUBLIC needs a signed-in person, and /users/{user_id}/... must be
    their own. New routes are protected without having to remember it."""
    if request.url.path in PUBLIC:
        return
    user = await accounts.user_for_token(session, request.cookies.get(accounts.COOKIE))
    if not user:
        await hit("guest", visitor_address(request), settings.rate_limit)
        raise HTTPException(401, "Please sign in.")
    if request.path_params.get("user_id", str(user.id)).lower() != str(user.id):
        raise HTTPException(403, "That isn't your account.")
    await hit("all", str(user.id), settings.rate_limit)
    request.state.user = user
    budget.current_user.set(user.id)


async def ai_limit(request: Request) -> None:
    """For routes that call the model. The spending limit itself is enforced on every call, in app/budget.py."""
    await hit("ai", str(request.state.user.id), settings.ai_rate_limit)


def visitor_address(request: Request) -> str:
    # Tunnels put the address they saw last; anything before it came from the visitor and could be made up.
    if settings.trust_proxy_ip and (seen := request.headers.get("x-forwarded-for")):
        address = seen.split(",")[-1].strip()
    else:
        address = request.client.host if request.client else "unknown"
    try:  # one IPv6 connection comes with a whole /64 of addresses, so count those as one visitor
        ip = ipaddress.ip_address(address)
        return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else address
    except ValueError:
        return address


app = FastAPI(
    title="HireMind", version="0.1.0", lifespan=lifespan, telemetry={"logs": False}, dependencies=[Depends(guard)]
)


@app.exception_handler(TooManyRequests)
async def too_many_handler(_: Request, exc: TooManyRequests):
    return JSONResponse({"detail": "That's a lot of requests. Wait a little and try again."}, status_code=429)


@app.exception_handler(BudgetExceeded)
async def budget_handler(_: Request, exc: BudgetExceeded):
    return JSONResponse({"detail": str(exc)}, status_code=402)


@app.exception_handler(accounts.SignInError)
async def sign_in_error_handler(_: Request, exc: accounts.SignInError):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    rid, start = uuid.uuid4().hex[:8], time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("rid=%s %s %s crashed", rid, request.method, request.url.path)
        return JSONResponse(
            {"detail": "internal error", "request_id": rid}, status_code=500
        )
    log.info(
        "rid=%s %s %s %d %.0fms",
        rid,
        request.method,
        request.url.path,
        response.status_code,
        (time.perf_counter() - start) * 1000,
    )
    response.headers["X-Request-ID"] = rid
    return response


app.add_middleware(Protect)  # added last, so it runs first


@app.exception_handler(services.NotFound)
async def not_found_handler(_: Request, exc: services.NotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(services.MissingResume)
async def missing_resume_handler(_: Request, exc: services.MissingResume):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# ---------------- health ----------------
@app.get("/health")
async def health():
    checks = {}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["db"] = f"error: {e.__class__.__name__}"
    try:
        await redis_client.ping()
        checks["redis"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["redis"] = f"error: {e.__class__.__name__}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse(
        {"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503
    )


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


# ---------------- accounts & resume ----------------
async def _signed_in(request: Request, response: Response, session: AsyncSession, user) -> dict:
    await accounts.end_session(session, request.cookies.get(accounts.COOKIE))
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    response.set_cookie(accounts.COOKIE, await accounts.start_session(session, user.id), httponly=True, secure=https,
                        samesite="lax", max_age=settings.session_days * 86400)
    return {"user_id": str(user.id), "email": user.email}


async def _limit_sign_in(request: Request, email: str) -> None:
    most, window = settings.sign_in_rate_limit.split("/")
    visitor = visitor_address(request)
    await hit("signin-from", visitor, f"{int(most) * 5}/{window}")
    # Per email and address: with the email alone, anyone could lock somebody else out by guessing wrong
    await hit("signin", f"{email.strip().lower()}:{visitor}", settings.sign_in_rate_limit)


@app.post("/auth/signup")
async def signup(body: SignUpIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    await _limit_sign_in(request, body.email)
    user = await accounts.sign_up(session, body.email, body.password, body.invite_code, body.name)
    return await _signed_in(request, response, session, user)


@app.post("/auth/signin")
async def signin(body: SignInIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    await _limit_sign_in(request, body.email)
    return await _signed_in(request, response, session, await accounts.sign_in(session, body.email, body.password))


@app.post("/auth/signout")
async def signout(request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    await accounts.end_session(session, request.cookies.get(accounts.COOKIE))
    response.delete_cookie(accounts.COOKIE)
    return {"ok": True}


@app.get("/auth/me")
async def me(request: Request, session: AsyncSession = Depends(get_session)):
    user = request.state.user
    return {"user_id": str(user.id), "email": user.email, "ai_budget_usd": settings.ai_budget_usd,
            "ai_spent_usd": round(float(await budget.spent(session, user.id)), 4)}


@app.post("/users/{user_id}/resume/edit", dependencies=[Depends(ai_limit)])
async def draft_resume(user_id: uuid.UUID, body: EditRequest, session: AsyncSession = Depends(get_session)):
    """Return a draft without writing to the uploaded file or search profile."""
    profile = await session.get(UserProfile, user_id)
    if not profile or not profile.resume_text:
        raise HTTPException(400, "Upload a resume first.")
    try:
        result = await edit_resume(profile.resume_text, body.focus)
    except BudgetExceeded:
        raise
    except Exception as exc:
        log.warning("Resume editor failed (%s)", type(exc).__name__)
        raise HTTPException(502, "Could not edit your resume. Please try again.") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/users/{user_id}/resume", dependencies=[Depends(ai_limit)])
async def upload_resume(
    user_id: uuid.UUID,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
):
    data = await file.read()
    if len(data) > settings.max_resume_mb * 1024 * 1024:
        raise HTTPException(413, f"resume must be under {settings.max_resume_mb} MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "please upload a PDF")
    try:
        resume_text = await pdf_to_text(data)
    except UnreadablePdf as e:  # damaged, password-protected, or too much work to read
        log.warning("unreadable PDF: %s", e)
        raise HTTPException(400, "couldn't open this PDF. Is it damaged or password-protected?")
    if len(resume_text) < 200:
        raise HTTPException(
            400, "couldn't read text from this PDF (is it a scanned image?)"
        )

    key = await save_resume(user_id, data)
    try:
        parsed = await extract_resume(resume_text)
    except BudgetExceeded:
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("resume extraction failed: %s", e)
        raise HTTPException(
            502, "The AI couldn't read your resume right now. Check the OpenAI API key and try again."
        )
    vec = (await aembed([f"{parsed.summary} Skills: {', '.join(parsed.skills)}"]))[0]

    profile = await session.get(UserProfile, user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id, preferences={})
        session.add(profile)
    profile.resume_key, profile.resume_text = key, resume_text
    profile.skills, profile.years_experience = parsed.skills, parsed.years_experience
    profile.parsed, profile.embedding = parsed.model_dump(), vec.tolist()
    await session.commit()
    await invalidate_user(user_id)
    return parsed.model_dump()


@app.get("/users/{user_id}/profile")
async def get_profile(user_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    profile = await session.get(UserProfile, user_id)
    if not profile:
        raise HTTPException(404, "no profile yet - upload a resume")
    return {
        "skills": profile.skills,
        "years_experience": profile.years_experience,
        "parsed": profile.parsed,
        "preferences": profile.preferences,
        "school": school_of(profile),
        "has_resume": bool(profile.resume_text),
    }


@app.put("/users/{user_id}/school")
async def set_school(user_id: uuid.UUID, body: SchoolIn, session: AsyncSession = Depends(get_session)):
    """The school to look for in application forms. An empty name turns the check off."""
    school = {"school": body.name.strip(), "school_other_names": body.other_names.strip()}
    await services.save_preferences(session, user_id, school)
    return {"name": school["school"], "other_names": school["school_other_names"]}


# ---------------- jobs ----------------
@app.get("/users/{user_id}/jobs")
async def search(
    user_id: uuid.UUID,
    q: str = "",
    remote_only: bool = False,
    internships_only: bool = False,
    limit: int = 20,
    session: AsyncSession = Depends(get_session),
):
    return await services.search_for_user(
        session, user_id, q, min(limit, 50), remote_only, internships_only=internships_only
    )


@app.post("/users/{user_id}/events")
async def log_event(
    user_id: uuid.UUID, body: EventIn, session: AsyncSession = Depends(get_session)
):
    await services.record_event(
        session, user_id, body.job_id, body.search_id, body.event
    )
    return {"ok": True}


@app.get("/users/{user_id}/jobs/{job_id}")
async def job_detail(
    user_id: uuid.UUID, job_id: int, session: AsyncSession = Depends(get_session)
):
    return await services.job_details(session, user_id, job_id)


@app.post("/users/{user_id}/jobs/{job_id}/apply")
async def apply_to_job(
    user_id: uuid.UUID,
    job_id: int,
    body: ApplyIn,
    session: AsyncSession = Depends(get_session),
):
    """Called when the user clicks Apply: logs the apply signal, tracks the application
    and returns the job's original listing URL (the browser opens it)."""
    job = await services.job_details(session, user_id, job_id)
    if body.search_id:
        await services.record_event(session, user_id, job_id, body.search_id, "click")
    status = job["application_status"]
    if status in (None, "saved"):  # don't downgrade "interview"/"offer" back to "applied"
        status = "applied"
        await services.upsert_application(session, user_id, job_id, status)
    return {"job_id": job_id, "url": job["url"], "status": status}


@app.post("/users/{user_id}/jobs/{job_id}/tailor", dependencies=[Depends(ai_limit)])
async def tailor(
    user_id: uuid.UUID,
    job_id: int,
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
):
    """AI (OpenAI) suggestions to tailor the user's resume to this job."""
    if not (settings.openai_api_key or settings.google_api_key):
        raise HTTPException(503, "AI is disabled: set OPENAI_API_KEY in .env")
    try:
        return await services.tailoring_for_job(session, user_id, job_id, refresh)
    except (services.NotFound, services.MissingResume, BudgetExceeded):
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("tailoring failed: %s", e)
        raise HTTPException(502, "The AI could not generate suggestions. Please try again.")


@app.get("/users/{user_id}/jobs/{job_id}/gap", dependencies=[Depends(ai_limit)])
async def gap(
    user_id: uuid.UUID, job_id: int, session: AsyncSession = Depends(get_session)
):
    return await services.job_skill_gap(session, user_id, job_id)


@app.post("/users/{user_id}/jobs/{job_id}/fit", dependencies=[Depends(ai_limit)])
async def fit(
    user_id: uuid.UUID,
    job_id: int,
    body: FitIn,
    session: AsyncSession = Depends(get_session),
):
    res = await services.fit_answer(session, user_id, job_id, body.question)
    return {"answer": res["answer"], "sources": res["sources"]}


# ---------------- applications ----------------
@app.post("/users/{user_id}/applications")
async def upsert_application(
    user_id: uuid.UUID,
    body: ApplicationIn,
    session: AsyncSession = Depends(get_session),
):
    return await services.upsert_application(
        session, user_id, body.job_id, body.status, body.notes
    )


@app.get("/users/{user_id}/applications")
async def applications(
    user_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    return await services.list_applications(session, user_id)


# ---------------- agent chat ----------------
@app.post("/chat", dependencies=[Depends(ai_limit)])
async def chat(
    body: ChatIn, request: Request
):
    user_id = request.state.user.id
    if request.app.state.graph is None:
        raise HTTPException(
            503, "Chat is disabled: no LLM API key configured on the server."
        )
    config = {
        "configurable": {
            "thread_id": f"{user_id}:{body.thread_id}",
            "user_id": str(user_id),
        },
        "recursion_limit": 12,
    }
    try:
        out = await request.app.state.graph.ainvoke(
            {"messages": [HumanMessage(body.message)]}, config
        )
    except BudgetExceeded:
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("agent failed: %s", e)
        raise HTTPException(502, "The assistant had a problem. Please try again.")
    return {"reply": text_of(out["messages"][-1])}
