"""AI resume tailoring: compare the user's resume with one job post and suggest concrete edits.

Uses the OpenAI model (settings.primary_model) with structured output; Gemini is only used as a
fallback if OpenAI fails or no OpenAI key is configured.
"""
import logging
import re

from app.extraction import extract_structured
from app.schemas import KeywordChecks, KeywordSuggestion, ResumeTailoring

log = logging.getLogger(__name__)

TAILOR_SYSTEM = (
    "You are an expert technical recruiter and resume coach. You will get a JOB POST and a candidate's RESUME. "
    "Give specific, actionable advice to tailor the resume to this exact role.\n"
    "Rules:\n"
    "- Be honest. Never suggest claiming skills, employers, degrees or results the resume does not support.\n"
    "- bullet_rewrites: pick the 3-5 resume bullets most relevant to the job, copy each one verbatim into "
    "'original', and rewrite it with a strong action verb, the job's vocabulary and measurable impact. "
    "If a number is unknown, use a placeholder like [X%] for the candidate to fill in.\n"
    "- keywords_to_add: ATS keywords from the job post that the resume already gives evidence for but does not "
    "state in the job's wording. For each one, copy the resume words that prove it into 'evidence'. The evidence "
    "must show the candidate did that exact thing, not something related: using Docker is not evidence of "
    "continuous deployment, and writing tests is not evidence of A/B testing or continuous integration. "
    "An empty list is a good answer. NEVER include a skill that you list in gaps.\n"
    "- gaps: missing requirements, and for each, a quick way to address it (a project, course, or how to "
    "surface adjacent experience).\n"
    "- Keep every item short (one or two sentences)."
)


KEYWORD_CHECK_SYSTEM = (
    "You check resume claims strictly. For each numbered pair, decide if the EVIDENCE alone proves the candidate "
    "has done what the KEYWORD says. proven=true only if the keyword is another name for, or a direct "
    "generalisation of, what the evidence describes. If it is merely related, commonly goes together with it, or "
    "needs an assumption, proven=false.\n"
    "Examples: 'Built dashboards in Tableau' proves 'data visualization'. 'Deployed an app on AWS' proves "
    "'cloud deployment' but not 'infrastructure as code'. 'Fixed bugs in a mobile app' does not prove "
    "'performance monitoring'."
)


def _normalize(text: str) -> str:
    """Lowercase and collapse whitespace, so PDF line breaks don't hide a genuine quote."""
    return " ".join(text.lower().split())


def is_quoted(evidence: str, resume_text: str) -> bool:
    """True if the evidence really appears in the resume, as whole words."""
    quote = _normalize(evidence).strip(" -•*.,;:\"'“”")
    return bool(quote) and re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", _normalize(resume_text)) is not None


def supported_keywords(result: ResumeTailoring, resume_text: str) -> list[KeywordSuggestion]:
    """Drop keywords the resume doesn't back up: suggesting those would mean claiming experience the
    candidate doesn't have. That covers made-up evidence and skills the model also listed as gaps.
    Keywords already in the resume are dropped too, since there is nothing to add."""
    gaps_text = " ".join(result.gaps).lower()
    return [k for k in result.keywords_to_add
            if k.keyword.lower() not in gaps_text and is_quoted(k.evidence, resume_text)
            and not is_quoted(k.keyword, resume_text)]


async def proven_keywords(keywords: list[KeywordSuggestion]) -> list[KeywordSuggestion]:
    """Second AI pass: a genuine quote can still be unrelated to its keyword. If the check fails, return
    nothing, because a missing suggestion is better than a false claim."""
    if not keywords:
        return []
    pairs = "\n".join(f"{i}. EVIDENCE: {k.evidence}\n   KEYWORD: {k.keyword}" for i, k in enumerate(keywords, 1))
    try:
        result = await extract_structured(KeywordChecks, KEYWORD_CHECK_SYSTEM, [], pairs)
    except Exception as e:  # noqa: BLE001  the rest of the advice is still useful
        log.warning("keyword check failed, dropping keywords: %s", e)
        return []
    verdicts = {c.number: c.proven for c in result.checks}
    return [k for i, k in enumerate(keywords, 1) if verdicts.get(i)]


async def tailor_resume(job, resume_text: str) -> ResumeTailoring:
    job_doc = (f"Title: {job.title}\nCompany: {job.company or 'n/a'}\nLocation: {job.location or 'n/a'}\n"
               f"Required skills: {', '.join(job.required_skills or job.tags or [])}\n\n"
               f"{(job.description or '')[:5000]}")
    prompt = f"JOB POST\n========\n{job_doc}\n\nRESUME\n======\n{resume_text[:6500]}"
    result = await extract_structured(ResumeTailoring, TAILOR_SYSTEM, [], prompt)
    result.keywords_to_add = await proven_keywords(supported_keywords(result, resume_text))
    return result
