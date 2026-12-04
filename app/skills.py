"""Skill normalisation, cheap keyword skill extraction, and skill-gap analysis."""
import re

ALIASES = {
    "js": "javascript", "ts": "typescript", "py": "python", "ml": "machine learning",
    "dl": "deep learning", "k8s": "kubernetes", "postgres": "postgresql", "psql": "postgresql",
    "node": "node.js", "nodejs": "node.js", "reactjs": "react", "react.js": "react",
    "gcp": "google cloud", "amazon web services": "aws", "sklearn": "scikit-learn",
    "nlp": "natural language processing", "llms": "llm", "large language models": "llm",
    "genai": "generative ai", "golang": "go", "tf": "tensorflow", "rest api": "rest", "restful": "rest",
    "ci/cd": "ci/cd", "github action": "github actions", "pgvector": "pgvector", "hf": "hugging face",
}

VOCAB = [
    "python", "java", "javascript", "typescript", "c++", "c#", "go", "rust", "kotlin", "swift", "scala", "sql",
    "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "kafka", "spark", "airflow", "dbt", "snowflake",
    "aws", "azure", "google cloud", "docker", "kubernetes", "terraform", "linux", "git", "github actions", "ci/cd",
    "fastapi", "django", "flask", "spring boot", "node.js", "express", "react", "next.js", "vue", "angular",
    "graphql", "rest", "microservices", "celery", "rabbitmq",
    "machine learning", "deep learning", "pytorch", "tensorflow", "scikit-learn", "pandas", "numpy",
    "natural language processing", "computer vision", "llm", "generative ai", "langchain", "langgraph",
    "rag", "vector database", "pgvector", "hugging face", "transformers", "openai", "prompt engineering",
    "lightgbm", "xgboost", "recommendation systems", "information retrieval", "mlops", "data analysis",
    "power bi", "tableau", "excel", "statistics", "android", "ios", "flutter",
]
_AMBIGUOUS = {"go", "rest", "excel", "swift", "express", "rag"}  # common English words: only trust them from tags


def normalize(skill: str) -> str:
    s = re.sub(r"\s+", " ", skill.strip().lower())
    return ALIASES.get(s, s)


def normalize_all(skills) -> list[str]:
    out, seen = [], set()
    for s in skills or []:
        n = normalize(str(s))
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def extract_skills_from_text(text: str, tags=None) -> list[str]:
    """Free, fast skill extraction used during ingestion when LLM extraction is off."""
    found = normalize_all(tags or [])
    lower = (text or "").lower()
    for v in VOCAB:
        if v in _AMBIGUOUS or v in found:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])", lower):
            found.append(v)
    return found


def skill_gap(user_skills, job_skills) -> dict:
    u, j = set(normalize_all(user_skills)), normalize_all(job_skills)
    matched = [s for s in j if s in u]
    missing = [s for s in j if s not in u]
    return {"matched": matched, "missing": missing,
            "coverage": round(len(matched) / len(j), 2) if j else None}
