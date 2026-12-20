"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the Invoice Intelligence backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"
    storage_dir: Path = Path("./storage")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/invoice_intel"
    test_database_url: str = (
        "postgresql+psycopg://postgres:postgres@localhost:5432/invoice_intel_test"
    )

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    chroma_persist_dir: Path = Path("./storage/chroma")
    chroma_collection_name: str = "invoice_chunks"

    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    embedder_provider: str = "sentence_transformers"
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dim: int = 384

    tesseract_cmd: str = ""
    poppler_path: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
