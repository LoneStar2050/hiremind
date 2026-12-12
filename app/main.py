"""FastAPI entry point. Run locally with:  uvicorn app.main:app --reload"""

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from langchain_core.messages import HumanMessage
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import services
from app.cache import invalidate_user, redis_client
from app.config import settings
from app.db import engine, get_session
from app.embeddings import aembed
from app.extraction import extract_resume
from app.llm import text_of
from app.models import User, UserProfile
from app.schemas import ApplicationIn, ApplyIn, ChatIn, EventIn, FitIn, UserIn
from app.search.rerank import warm_up
from app.storage import pdf_to_text, save_resume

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
        log.info("HireMind started")
        yield
    await engine.dispose()


app = FastAPI(
    title="HireMind", version="0.1.0", lifespan=lifespan, telemetry={"logs": False}
)

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=settings.redis_url,
    default_limits=[settings.rate_limit],
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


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


@app.exception_handler(services.NotFound)
async def not_found_handler(_: Request, exc: services.NotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(services.MissingResume)
async def missing_resume_handler(_: Request, exc: services.MissingResume):
    return JSONResponse({"detail": str(exc)}, status_code=400)


async def require_user(user_id: uuid.UUID, session: AsyncSession) -> User:
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(404, "user not found")
    return user


# ---------------- health ----------------
@app.get("/health")
@limiter.exempt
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
@limiter.exempt
async def index():
    return FileResponse(STATIC / "index.html")


# ---------------- users & resume ----------------
@app.post("/users")
async def create_user(body: UserIn, session: AsyncSession = Depends(get_session)):
    email = body.email.strip().lower()
    user = await session.scalar(select(User).where(User.email == email))
    if not user:
        user = User(email=email, name=body.name)
        session.add(user)
        await session.commit()
    return {"user_id": str(user.id), "email": user.email}


@app.post("/users/{user_id}/resume")
async def upload_resume(
    user_id: uuid.UUID,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
):
    await require_user(user_id, session)
    data = await file.read()
    if len(data) > settings.max_resume_mb * 1024 * 1024:
        raise HTTPException(413, f"resume must be under {settings.max_resume_mb} MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "please upload a PDF")
    resume_text = pdf_to_text(data)
    if len(resume_text) < 200:
        raise HTTPException(
            400, "couldn't read text from this PDF (is it a scanned image?)"
        )

    key = await save_resume(user_id, data)
    try:
        parsed = await extract_resume(resume_text)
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
    }


# ---------------- jobs ----------------
@app.get("/users/{user_id}/jobs")
async def search(
    user_id: uuid.UUID,
    q: str = "",
    remote_only: bool = False,
    limit: int = 20,
    session: AsyncSession = Depends(get_session),
):
    await require_user(user_id, session)
    return await services.search_for_user(
        session, user_id, q, min(limit, 50), remote_only
    )


@app.post("/users/{user_id}/events")
async def log_event(
    user_id: uuid.UUID, body: EventIn, session: AsyncSession = Depends(get_session)
):
    await require_user(user_id, session)
    await services.record_event(
        session, user_id, body.job_id, body.search_id, body.event
    )
    return {"ok": True}


@app.get("/users/{user_id}/jobs/{job_id}")
async def job_detail(
    user_id: uuid.UUID, job_id: int, session: AsyncSession = Depends(get_session)
):
    await require_user(user_id, session)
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
    await require_user(user_id, session)
    job = await services.job_details(session, user_id, job_id)
    if body.search_id:
        await services.record_event(session, user_id, job_id, body.search_id, "click")
    status = job["application_status"]
    if status in (None, "saved"):  # don't downgrade "interview"/"offer" back to "applied"
        status = "applied"
        await services.upsert_application(session, user_id, job_id, status)
    return {"job_id": job_id, "url": job["url"], "status": status}


@app.post("/users/{user_id}/jobs/{job_id}/tailor")
@limiter.limit("10/minute")
async def tailor(
    request: Request,
    user_id: uuid.UUID,
    job_id: int,
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
):
    """AI (OpenAI) suggestions to tailor the user's resume to this job."""
    await require_user(user_id, session)
    if not (settings.openai_api_key or settings.google_api_key):
        raise HTTPException(503, "AI is disabled: set OPENAI_API_KEY in .env")
    try:
        return await services.tailoring_for_job(session, user_id, job_id, refresh)
    except (services.NotFound, services.MissingResume):
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("tailoring failed: %s", e)
        raise HTTPException(502, "The AI could not generate suggestions. Please try again.")


@app.get("/users/{user_id}/jobs/{job_id}/gap")
async def gap(
    user_id: uuid.UUID, job_id: int, session: AsyncSession = Depends(get_session)
):
    await require_user(user_id, session)
    return await services.job_skill_gap(session, user_id, job_id)


@app.post("/users/{user_id}/jobs/{job_id}/fit")
async def fit(
    user_id: uuid.UUID,
    job_id: int,
    body: FitIn,
    session: AsyncSession = Depends(get_session),
):
    await require_user(user_id, session)
    res = await services.fit_answer(session, user_id, job_id, body.question)
    return {"answer": res["answer"], "sources": res["sources"]}


# ---------------- applications ----------------
@app.post("/users/{user_id}/applications")
async def upsert_application(
    user_id: uuid.UUID,
    body: ApplicationIn,
    session: AsyncSession = Depends(get_session),
):
    await require_user(user_id, session)
    return await services.upsert_application(
        session, user_id, body.job_id, body.status, body.notes
    )


@app.get("/users/{user_id}/applications")
async def applications(
    user_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    await require_user(user_id, session)
    return await services.list_applications(session, user_id)


# ---------------- agent chat ----------------
@app.post("/chat")
async def chat(
    body: ChatIn, request: Request, session: AsyncSession = Depends(get_session)
):
    await require_user(body.user_id, session)
    if request.app.state.graph is None:
        raise HTTPException(
            503, "Chat is disabled: no LLM API key configured on the server."
        )
    config = {
        "configurable": {
            "thread_id": f"{body.user_id}:{body.thread_id}",
            "user_id": str(body.user_id),
        },
        "recursion_limit": 12,
    }
    try:
        out = await request.app.state.graph.ainvoke(
            {"messages": [HumanMessage(body.message)]}, config
        )
    except Exception as e:  # noqa: BLE001
        log.exception("agent failed: %s", e)
        raise HTTPException(502, "The assistant had a problem. Please try again.")
    return {"reply": text_of(out["messages"][-1])}
