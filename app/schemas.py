"""Pydantic models. The first two are the 'structured output' schemas the LLM must fill."""
from typing import Literal

from pydantic import BaseModel, Field


class ResumeProfile(BaseModel):
    name: str | None = Field(None, description="Candidate's full name")
    skills: list[str] = Field(default_factory=list,
                              description="Technical skills, tools and frameworks, short canonical names e.g. 'Python', 'PostgreSQL'")
    years_experience: float = Field(0, ge=0, description="Total years of professional/internship experience")
    education: list[str] = Field(default_factory=list, description="Degrees with institution")
    past_roles: list[str] = Field(default_factory=list, description="Job or internship titles")
    projects: list[str] = Field(default_factory=list, description="Project names, one line each")
    summary: str = Field("", description="Two-sentence neutral summary of the candidate")


class JobProfile(BaseModel):
    required_skills: list[str] = Field(default_factory=list, description="Must-have skills, short canonical names")
    nice_to_have_skills: list[str] = Field(default_factory=list)
    seniority: Literal["intern", "entry", "mid", "senior", "unknown"] = "unknown"
    min_years_experience: float = Field(0, ge=0)


class JudgeScore(BaseModel):
    """LLM-as-a-judge output used in eval/rag_eval.py."""
    faithfulness: int = Field(ge=1, le=5, description="5 = every claim is supported by the sources")
    relevance: int = Field(ge=1, le=5, description="5 = directly answers the question")
    citations_ok: bool = Field(description="True if the citations point to sources that support the claims")
    reason: str


class BulletRewrite(BaseModel):
    original: str = Field(description="A bullet or line copied from the resume, verbatim")
    suggested: str = Field(description="Rewritten version tailored to the job: action verb, concrete impact, "
                                       "job keywords. Must not invent facts; use [X] placeholders for numbers "
                                       "the candidate should fill in")
    reason: str = Field(description="One sentence: why this version is stronger for this role")


class KeywordSuggestion(BaseModel):
    # evidence comes first so the model has to find support before it names the keyword
    evidence: str = Field(description="The resume words that prove this experience, copied verbatim and unshortened "
                                      "from a single line")
    keyword: str = Field(description="Term from the job post that names the same thing the evidence describes")


class KeywordCheck(BaseModel):
    number: int = Field(description="The number of the pair being judged")
    reason: str = Field(description="A few words: what the evidence shows versus what the keyword claims")
    proven: bool


class KeywordChecks(BaseModel):
    """Second-pass verdicts on whether each keyword is proven by its evidence."""
    checks: list[KeywordCheck]


class ResumeTailoring(BaseModel):
    """Structured resume-tailoring advice for one job, produced by the LLM."""
    match_score: int = Field(ge=0, le=100, description="Honest estimate of how well the resume fits the job today")
    verdict: str = Field(description="One or two sentences summarising the fit")
    strengths: list[str] = Field(default_factory=list,
                                 description="What in the resume already matches the job; reference specifics")
    gaps: list[str] = Field(default_factory=list,
                            description="Requirements of the job that the resume does not show")
    keywords_to_add: list[KeywordSuggestion] = Field(default_factory=list,
                                                     description="Job-post terms the resume already proves but words "
                                                                 "differently. Empty if there are none")
    bullet_rewrites: list[BulletRewrite] = Field(default_factory=list,
                                                 description="3-5 rewrites of existing resume bullets")
    suggested_summary: str = Field("", description="A 2-3 sentence professional summary tailored to this role, "
                                                   "using only facts from the resume")
    section_tips: list[str] = Field(default_factory=list,
                                    description="Concrete changes to structure/sections: what to move up, "
                                                "cut, add (e.g. a project that proves a missing skill)")


# ----- API request bodies -----
PASSWORD_MIN = 8


class SignInIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)


class SignUpIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=PASSWORD_MIN, max_length=200)
    invite_code: str = Field(max_length=200)
    name: str | None = Field(None, max_length=255)


class EventIn(BaseModel):
    job_id: int
    search_id: str
    event: Literal["click", "apply"]


class FitIn(BaseModel):
    question: str = Field("Why am I a good fit for this job?", max_length=1000)


class ApplicationIn(BaseModel):
    job_id: int
    status: Literal["saved", "applied", "interview", "offer", "rejected"] = "saved"
    notes: str = ""


class ApplyIn(BaseModel):
    search_id: str | None = Field(None, max_length=32)


class SchoolIn(BaseModel):
    name: str = Field("", max_length=200)
    other_names: str = Field("", max_length=500, description="Separated by commas")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str = Field("default", max_length=64)
