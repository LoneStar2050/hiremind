from app.skills import extract_skills_from_text, normalize_all, skill_gap


def test_normalize_aliases_and_dedupe():
    assert normalize_all(["JS", "javascript", " Postgres ", "k8s"]) == ["javascript", "postgresql", "kubernetes"]


def test_skill_gap():
    gap = skill_gap(["Python", "SQL"], ["python", "docker", "postgres", "sql"])
    assert gap["matched"] == ["python", "sql"]
    assert gap["missing"] == ["docker", "postgresql"]
    assert gap["coverage"] == 0.5


def test_keyword_extraction_skips_ambiguous_words():
    skills = extract_skills_from_text("We go fast. Build FastAPI services on AWS with Docker.", tags=[])
    assert "fastapi" in skills and "aws" in skills and "docker" in skills
    assert "go" not in skills
