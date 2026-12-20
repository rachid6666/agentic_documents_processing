"""Shared contract primitives and enumerations."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

SCHEMA_VERSION: Literal["1.0.0"] = "1.0.0"

Identifier = Annotated[
    str,
    StringConstraints(
        min_length=3,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
PageRotation = Literal[0, 90, 180, 270]
SchemaVersion = Literal["1.0.0"]
CoordinateConvention = Literal["pdf_top_left_v1"]


class StrictModel(BaseModel):
    """Base for persisted contracts: unknown fields are rejected."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        allow_inf_nan=False,
        json_schema_serialization_defaults_required=True,
    )


class DocumentRevisionStatus(StrEnum):
    EXTRACTED = "extracted"
    CORRECTED = "corrected"
    REVIEWED = "reviewed"


class BlockType(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    IMAGE = "image"
    LIST = "list"
    QUOTE = "quote"
    CODE = "code"
    UNKNOWN = "unknown"
    PAGE_FURNITURE = "page_furniture"


class MappingPrecision(StrEnum):
    EXACT = "exact"
    APPROXIMATE = "approximate"
    SECTION_ONLY = "section_only"
    PAGE_ONLY = "page_only"
    UNRESOLVED = "unresolved"


class NumberingBasis(StrEnum):
    SOURCE = "source"
    INFERRED = "inferred"
    UNRESOLVED = "unresolved"
    NOT_APPLICABLE = "not_applicable"


class FindingCategory(StrEnum):
    STRUCTURE = "structure"
    MAPPING = "mapping"
    CONTENT = "content"
    TABLE = "table"
    IMAGE = "image"
    MODEL = "model"
    POLICY = "policy"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class FindingStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    ACCEPTED_RISK = "accepted_risk"


class EditType(StrEnum):
    SET_HEADING_LEVEL = "set_heading_level"
    MERGE_BLOCKS = "merge_blocks"
    SPLIT_BLOCK = "split_block"
    REMOVE_PAGE_FURNITURE = "remove_page_furniture"
    MOVE_SECTION = "move_section"
    RENUMBER_SECTION = "renumber_section"
    UPDATE_IMAGE_REFERENCE = "update_image_reference"
    REPLACE_MARKDOWN = "replace_markdown"
    NORMALIZE_LIST = "normalize_list"
    ASSOCIATE_SECTION_NUMBER = "associate_section_number"
    MOVE_IMAGE = "move_image"


class EditStatus(StrEnum):
    PROPOSED = "proposed"
    APPLIED = "applied"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class ProviderName(StrEnum):
    OPENAI = "openai"
    DEEPSEEK = "deepseek"
    OLLAMA = "ollama"
    MISTRAL = "mistral"
    OTHER = "other"


class ModelCallStage(StrEnum):
    EXTRACTION = "extraction"
    CORRECTION = "correction"
    EVALUATION = "evaluation"
    GRAPHIFY = "graphify"


class ModelCallStatus(StrEnum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


class UsageBasis(StrEnum):
    ACTUAL = "actual"
    ESTIMATED = "estimated"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    APPLICATION_CACHE_REUSE = "application_cache_reuse"


class BillingStatus(StrEnum):
    BILLED = "billed"
    INCLUDED = "included"
    LOCAL_ZERO_API_SPEND = "local_zero_api_spend"
    APPLICATION_CACHE_REUSE = "application_cache_reuse"
    UNKNOWN = "unknown"


class CacheStatus(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    MISS = "miss"
    HIT = "hit"
    UNKNOWN = "unknown"


class ReasoningTokenAccounting(StrEnum):
    INCLUDED_IN_OUTPUT = "included_in_output"
    SEPARATE = "separate"
    NOT_REPORTED = "not_reported"


class PricingStatus(StrEnum):
    KNOWN = "known"
    LOCAL_ZERO_API_SPEND = "local_zero_api_spend"
    UNKNOWN = "unknown"


class CostBasis(StrEnum):
    ACTUAL = "actual"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"
    LOCAL_ZERO_API_SPEND = "local_zero_api_spend"
    APPLICATION_CACHE_REUSE = "application_cache_reuse"


class HardwareCostTreatment(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    EXCLUDED = "excluded"
