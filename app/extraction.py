"""Resume / job-post -> structured profile, using few-shot prompts + Pydantic structured output + retries."""
import logging

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from app.llm import structured_llm
from app.schemas import JobProfile, ResumeProfile
from app.skills import normalize_all

log = logging.getLogger(__name__)

RESUME_SYSTEM = (
    "You extract structured data from resumes. Only use facts written in the resume; never invent skills. "
    "Use short canonical skill names (e.g. 'PostgreSQL' not 'Postgres DB'). If something is missing, leave it empty."
)
RESUME_EXAMPLES = [(
    "ANANYA RAO | ananya@mail.com\nB.Tech CSE, VIT Vellore (2021-2025)\n"
    "Intern, Data Team, Swiggy (May-Jul 2024): built Airflow pipelines in Python, wrote SQL on Postgres.\n"
    "Projects: Movie recommender (PyTorch, FastAPI). Skills: Python, SQL, Docker, Git, scikit-learn",
    ResumeProfile(name="Ananya Rao", skills=["Python", "SQL", "PostgreSQL", "Airflow", "PyTorch", "FastAPI",
                                              "Docker", "Git", "scikit-learn"],
                  years_experience=0.25, education=["B.Tech CSE, VIT Vellore (2025)"],
                  past_roles=["Data Intern, Swiggy"], projects=["Movie recommender"],
                  summary="Final-year CSE student with data engineering internship experience. "
                          "Works mainly with Python, SQL and ML tooling."),
)]

JOB_SYSTEM = (
    "You extract requirements from job postings. Required = explicitly must-have; nice-to-have = 'plus', "
    "'preferred', 'bonus'. Use short canonical skill names. Seniority from title and years asked."
)
JOB_EXAMPLES = [(
    "Backend Engineer (0-2 yrs). You will build APIs in Python/FastAPI on AWS. Must know SQL and Docker. "
    "Experience with Kafka is a plus.",
    JobProfile(required_skills=["Python", "FastAPI", "AWS", "SQL", "Docker"], nice_to_have_skills=["Kafka"],
               seniority="entry", min_years_experience=0),
)]


async def extract_structured(schema: type[BaseModel], system: str, examples, text: str, max_attempts: int = 3):
    llm = structured_llm(schema)
    messages = [SystemMessage(system)]
    for example_in, example_out in examples:  # few-shot examples
        messages += [HumanMessage(example_in), AIMessage(example_out.model_dump_json())]
    messages.append(HumanMessage(text[:12000]))

    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = await llm.ainvoke(messages)
            if isinstance(result, dict):
                result = schema.model_validate(result)
            if result is None:
                raise ValueError("model returned no structured output")
            return result
        except (ValidationError, OutputParserException, ValueError) as e:
            last_error = e
            log.warning("structured extraction attempt %d failed: %s", attempt, e)
            # Tell the model what went wrong and ask again
            messages.append(HumanMessage(f"Your last answer was not valid ({e}). "
                                         "Return ONLY JSON that matches the schema exactly."))
    raise last_error


async def extract_resume(text: str) -> ResumeProfile:
    profile = await extract_structured(ResumeProfile, RESUME_SYSTEM, RESUME_EXAMPLES, text)
    profile.skills = normalize_all(profile.skills)
    return profile


async def extract_job(text: str) -> JobProfile:
    jp = await extract_structured(JobProfile, JOB_SYSTEM, JOB_EXAMPLES, text)
    jp.required_skills = normalize_all(jp.required_skills)
    jp.nice_to_have_skills = normalize_all(jp.nice_to_have_skills)
    return jp
