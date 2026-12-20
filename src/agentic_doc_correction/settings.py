"""Backend configuration. Secrets are never included in API responses."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field

from agentic_doc_correction.contracts import StrictModel

ROOT = Path(__file__).resolve().parents[2]


class Settings(StrictModel):
    extraction_backend: Literal["docling", "mistral"] = "docling"
    database_url: str = "sqlite:///./var/document-correction.db"
    redis_url: str = "redis://localhost:6379/0"
    job_backend: Literal["thread", "rq"] = "thread"
    artifact_root: Path = ROOT / "artifacts"
    access_token: str = ""
    seed_fixture: bool = True
    upload_limit_bytes: int = Field(default=50 * 1024 * 1024, gt=0)
    max_pages: int = Field(default=2000, gt=0)
    max_asset_count: int = Field(default=500, ge=0)
    max_calls_per_run: int = Field(default=40, ge=0)
    max_repair_attempts: int = Field(default=2, ge=0)
    max_tool_calls: int = Field(default=8, ge=0)
    context_block_limit: int = Field(default=12, ge=1, le=50)
    max_run_seconds: int = Field(default=1800, gt=0)
    document_budget: str = Field(default="5.00", pattern=r"^\d+(?:\.\d+)?$")
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    model_catalog_path: Path = ROOT / "config/models.example.yaml"
    pricing_path: Path = ROOT / "config/pricing.yaml"
    prompt_path: Path = ROOT / "prompts/correction/v2/correct-document.md"

    @classmethod
    def from_environment(cls) -> Settings:
        load_dotenv(ROOT / ".env", override=False)
        values = {
            "extraction_backend": os.getenv("EXTRACTION_BACKEND", "docling"),
            "database_url": os.getenv("DATABASE_URL", "sqlite:///./var/document-correction.db"),
            "redis_url": os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            "job_backend": os.getenv("JOB_BACKEND", "thread"),
            "artifact_root": os.getenv("ARTIFACT_ROOT", str(ROOT / "artifacts")),
            "access_token": os.getenv("APP_ACCESS_TOKEN", ""),
            "seed_fixture": os.getenv("SEED_FIXTURE", "true"),
            "document_budget": os.getenv("DOCUMENT_BUDGET_AMOUNT", "5.00"),
            "currency": os.getenv("DOCUMENT_BUDGET_CURRENCY", "EUR"),
            "max_calls_per_run": os.getenv("CORRECTION_MAX_MODEL_CALLS", "40"),
            "max_repair_attempts": os.getenv("CORRECTION_MAX_REPAIR_ATTEMPTS", "2"),
            "max_tool_calls": os.getenv("CORRECTION_MAX_TOOL_CALLS", "8"),
            "context_block_limit": os.getenv("CORRECTION_CONTEXT_BLOCK_LIMIT", "12"),
            "max_run_seconds": os.getenv("CORRECTION_MAX_SECONDS", "1800"),
            "upload_limit_bytes": os.getenv("UPLOAD_LIMIT_BYTES", str(50 * 1024 * 1024)),
            "max_pages": os.getenv("MAX_DOCUMENT_PAGES", "2000"),
            "max_asset_count": os.getenv("MAX_ASSET_COUNT", "500"),
            "model_catalog_path": os.getenv(
                "MODEL_CONFIG_PATH", str(ROOT / "config/models.example.yaml")
            ),
            "pricing_path": os.getenv("PRICING_CONFIG_PATH", str(ROOT / "config/pricing.yaml")),
            "prompt_path": os.getenv(
                "PROMPT_CONFIG_PATH", str(ROOT / "prompts/correction/v2/correct-document.md")
            ),
        }
        return cls.model_validate(values)
