"""Pydantic models. The first two are the 'structured output' schemas the LLM must fill."""
import uuid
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


# ----- API request bodies -----
class UserIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    name: str | None = None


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


class ChatIn(BaseModel):
    user_id: uuid.UUID
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str = Field("default", max_length=64)
