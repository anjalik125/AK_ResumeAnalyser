"""
Resume Analyser POC - Configuration
Cost-optimized settings for scaling from 500 to 2,00,000 resumes.
ALL storage is cloud-based: Qdrant Cloud + PostgreSQL. Nothing on local disk/memory.
"""
import os
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Project ──────────────────────────────────────────────
    PROJECT_NAME: str = "Resume Analyser POC"
    VERSION: str = "1.0.0"
    DEBUG: bool = True

    # ── Paths (temp only — processing, not storage) ──────────
    DATA_DIR: str = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
    RESUMES_DIR: str = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "resumes")
    PROCESSED_DIR: str = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "processed")

    # ── Azure Blob Storage (resume source) ───────────────────
    AZURE_STORAGE_CONNECTION_STRING: str = ""   # set in .env
    AZURE_BLOB_CONTAINER: str = "resumes"
    USE_BLOB_STORAGE: bool = True

    # ── Embedding Model (Open Source - FREE) ─────────────────
    EMBEDDING_MODEL: str = "BAAI/bge-base-en-v1.5"
    EMBEDDING_DIMENSION: int = 768

    # ── Cross-Encoder for Re-ranking (Open Source - FREE) ────
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-12-v2"

    # ── NER / Skill Extraction ───────────────────────────────
    SPACY_MODEL: str = "en_core_web_sm"

    # ── Qdrant Cloud (vector DB — all vectors stored here) ───
    # Get free cluster at https://cloud.qdrant.io
    QDRANT_CLOUD_URL: str = ""          # e.g. "https://xyz.us-east4-0.gcp.cloud.qdrant.io:6333"
    QDRANT_CLOUD_API_KEY: str = ""      # your API key from Qdrant Cloud dashboard
    QDRANT_COLLECTION: str = "resumes"

    # ── PostgreSQL (metadata, sync state, candidate index) ───
    # All metadata stored in PostgreSQL, NOTHING on local disk
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5433
    POSTGRES_DB: str = "resume_analyser"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "Anjali"
    POSTGRES_SSLMODE: str = "disable"       # "disable" to fix certificate issues

    @property
    def POSTGRES_URL(self) -> str:
        return (
            f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
            f"?sslmode={self.POSTGRES_SSLMODE}"
        )

    # ── Chunking Strategy ────────────────────────────────────
    CHUNK_SIZE: int = 512
    CHUNK_OVERLAP: int = 64
    MAX_CHUNKS_PER_RESUME: int = 20

    # ── Search & Retrieval ───────────────────────────────────
    BM25_WEIGHT: float = 0.3
    SEMANTIC_WEIGHT: float = 0.7
    TOP_K_RETRIEVAL: int = 50
    TOP_K_RERANK: int = 10
    SIMILARITY_THRESHOLD: float = 0.45

    # ── Weekly Batch Processing ──────────────────────────────
    BATCH_SIZE: int = 100
    WEEKLY_CRON_DAY: str = "sun"
    WEEKLY_CRON_HOUR: int = 2

    # ── Azure OpenAI (for human-like chat responses) ─────────
    AZURE_OPENAI_ENDPOINT: str = ""
    AZURE_OPENAI_API_KEY: str = ""
    AZURE_OPENAI_DEPLOYMENT: str = "gpt-4o-mini"
    AZURE_OPENAI_API_VERSION: str = "2024-08-01-preview"

    class Config:
        env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
        env_file_encoding = "utf-8"


settings = Settings()
