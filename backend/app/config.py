"""Application settings, loaded from environment variables or a .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Enterprise RAG"
    environment: str = "development"

    llm_provider: str = "groq"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    # Retrieval and answering
    retrieval_top_k: int = 5
    retrieval_candidates: int = 20      # chunks fetched per query before reranking
    hybrid_search: bool = True          # semantic + keyword search
    query_rewriting: bool = True        # extra LLM call that rewrites the question into search queries
    reranker_enabled: bool = True
    evidence_check: bool = True         # extra LLM call: are the passages enough to answer?
    claim_verification: bool = True     # extra LLM call: do the quotes support each claim?
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"  # orders evidence only
    # Evidence threshold (semantic similarity of the best passage): below it the question
    # is refused without calling the LLM.
    # Calibrated on data/eval (see docs/evaluation.md); re-check when documents change.
    min_retrieval_score: float = 0.55

    # Use ":memory:" for tests and quick experiments without a server.
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "company_chunks"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    database_url: str = "postgresql+psycopg://rag:rag_password@localhost:5432/enterprise_rag"

    # Security
    jwt_secret: str = ""                # at least 32 characters; required outside development
    access_token_minutes: int = 60
    cors_origins: str = "http://localhost:5173"  # comma-separated frontend origins

    # Sites allowed to show the app inside a frame, e.g. "https://huggingface.co" for a Space.
    # Empty: no site may (the safe default).
    frame_ancestors: str = ""
    questions_per_hour: int = 0         # per user; 0 means no limit (protects a shared LLM key)

    # Public demo (docs/huggingface.md): an employee account made at startup by app.demo_setup.
    demo_email: str = ""
    demo_password: str = ""
    demo_show_login: bool = False       # show the demo e-mail and password on the login page

    # Uploads
    max_upload_mb: int = 20
    upload_dir: str = ""                # empty: <repository>/uploads

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
