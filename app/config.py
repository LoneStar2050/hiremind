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
    # The cross-encoder is the slowest part of a search: its cost grows with both of these.
    cross_encoder_max_length: int = 256   # tokens of query + job text it reads
    rerank_candidates: int = 30           # how many retrieved jobs it scores
    ranker_path: str = "models/ranker.txt"
    preload_models: bool = False          # load both models at API startup, not on the first search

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
    rate_limit: str = "30/minute"         # per person
    ai_rate_limit: str = "10/minute"      # per person, for requests that use AI
    sign_in_rate_limit: str = "10/15 minutes"   # tries per email from one address, and five times that per address
    # Behind a tunnel every visitor seems to share one address. Turn this on there (and only there, because
    # otherwise visitors could fake it) to read the real one.
    trust_proxy_ip: bool = False

    # Accounts
    invite_code: str = ""                 # needed to sign up; empty = nobody can
    max_accounts: int = 20                # so the most AI can cost is this times ai_budget_usd
    session_days: int = 30
    ai_budget_usd: float = 0.50           # per person, in total
    ai_max_output_tokens: int = 4000      # longest answer from one AI call

    max_resume_mb: int = 5

    @property
    def checkpoint_db_url(self) -> str:
        """LangGraph's Postgres checkpointer uses psycopg, which wants a plain postgresql:// URL."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://")


settings = Settings()
