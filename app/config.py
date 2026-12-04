"""All settings come from environment variables / the .env file."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLMs
    openai_api_key: str = ""
    google_api_key: str = ""
    primary_model: str = "gpt-4o-mini"
    fallback_model: str = "gemini-2.5-flash"

    # Infra
    database_url: str = "postgresql+asyncpg://hiremind:hiremind@localhost:5432/hiremind"
    redis_url: str = "redis://localhost:6379/0"

    # Embeddings / ranking
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    cross_encoder_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    ranker_path: str = "models/ranker.txt"

    # Storage
    s3_bucket: str = ""
    aws_region: str = "ap-south-1"
    local_upload_dir: str = "uploads"

    # Jobs index
    job_stale_days: int = 3      # not seen in any feed for this long -> inactive
    job_ttl_days: int = 30       # inactive for this long -> deleted
    extract_jobs_with_llm: bool = False

    # RAG
    rag_chunk_size: int = 600
    rag_chunk_overlap: int = 80

    # API
    rate_limit: str = "30/minute"
    max_resume_mb: int = 5

    @property
    def checkpoint_db_url(self) -> str:
        """LangGraph's Postgres checkpointer uses psycopg, which wants a plain postgresql:// URL."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://")


settings = Settings()
