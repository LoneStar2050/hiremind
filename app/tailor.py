"""AI resume tailoring: compare the user's resume with one job post and suggest concrete edits.

Uses the OpenAI model (settings.primary_model) with structured output; Gemini is only used as a
fallback if OpenAI fails or no OpenAI key is configured.
"""
from app.extraction import extract_structured
from app.schemas import ResumeTailoring

TAILOR_SYSTEM = (
    "You are an expert technical recruiter and resume coach. You will get a JOB POST and a candidate's RESUME. "
    "Give specific, actionable advice to tailor the resume to this exact role.\n"
    "Rules:\n"
    "- Be honest. Never suggest claiming skills, employers, degrees or results the resume does not support.\n"
    "- bullet_rewrites: pick the 3-5 resume bullets most relevant to the job, copy each one verbatim into "
    "'original', and rewrite it with a strong action verb, the job's vocabulary and measurable impact. "
    "If a number is unknown, use a placeholder like [X%] for the candidate to fill in.\n"
    "- keywords_to_add: ATS keywords from the job post that the resume already gives evidence for but does not "
    "state in the job's wording. NEVER include a skill that you list in gaps.\n"
    "- gaps: missing requirements, and for each, a quick way to address it (a project, course, or how to "
    "surface adjacent experience).\n"
    "- Keep every item short (one or two sentences)."
)


async def tailor_resume(job, resume_text: str) -> ResumeTailoring:
    job_doc = (f"Title: {job.title}\nCompany: {job.company or 'n/a'}\nLocation: {job.location or 'n/a'}\n"
               f"Required skills: {', '.join(job.required_skills or job.tags or [])}\n\n"
               f"{(job.description or '')[:5000]}")
    prompt = f"JOB POST\n========\n{job_doc}\n\nRESUME\n======\n{resume_text[:6500]}"
    result = await extract_structured(ResumeTailoring, TAILOR_SYSTEM, [], prompt)
    # Small models sometimes suggest adding keywords for skills they just listed as missing;
    # recommending those would mean claiming experience the candidate doesn't have.
    gaps_text = " ".join(result.gaps).lower()
    result.keywords_to_add = [k for k in result.keywords_to_add if k.lower() not in gaps_text]
    return result
