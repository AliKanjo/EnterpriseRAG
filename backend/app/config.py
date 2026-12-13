"""Application settings, loaded from environment variables or a .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Enterprise RAG"
    environment: str = "development"

    llm_provider: str = "groq"
    groq_api_key: str = ""

    # Use ":memory:" for tests and quick experiments without a server.
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "company_chunks"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    database_url: str = "postgresql://rag:rag_password@localhost:5432/enterprise_rag"

    jwt_secret: str = ""
    max_upload_mb: int = 20

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
