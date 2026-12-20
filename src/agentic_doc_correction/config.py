"""Versioned model-profile configuration and data-classification policy."""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import Field, model_validator

from agentic_doc_correction.contracts import (
    SCHEMA_VERSION,
    Identifier,
    NonEmptyText,
    ProviderName,
    SchemaVersion,
    StrictModel,
)


class DataClassification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"


class DataResidency(StrEnum):
    LOCAL = "local"
    EU = "eu"
    PUBLIC_ONLY = "public_only"
    UNSPECIFIED = "unspecified"


class ModelProfile(StrictModel):
    profile_id: Identifier
    display_name: NonEmptyText
    provider: ProviderName
    model_id: NonEmptyText
    endpoint_env: NonEmptyText
    api_key_env: NonEmptyText | None = None
    allowed_data_classifications: list[DataClassification] = Field(min_length=1)
    requested_context_tokens: int = Field(gt=0)
    max_context_tokens: int = Field(gt=0)
    input_token_budget: int = Field(gt=0)
    output_token_budget: int = Field(gt=0)
    timeout_seconds: int = Field(gt=0, le=1800)
    max_concurrency: int = Field(ge=1, le=64)
    max_retries: int = Field(ge=0, le=10)
    data_residency: DataResidency
    allowed_endpoint_hosts: list[NonEmptyText] = Field(default_factory=list)
    enabled: bool = True
    supports_vision: bool = False
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None = (
        None
    )
    notes: str | None = None

    @model_validator(mode="after")
    def budgets_fit_context(self) -> Self:
        if self.requested_context_tokens > self.max_context_tokens:
            raise ValueError("requested_context_tokens cannot exceed max_context_tokens")
        if self.input_token_budget + self.output_token_budget > self.requested_context_tokens:
            raise ValueError("input and output budgets must fit in the requested context")
        if len(self.allowed_data_classifications) != len(set(self.allowed_data_classifications)):
            raise ValueError("allowed_data_classifications must be unique")
        if self.provider is ProviderName.MISTRAL and self.data_residency is not DataResidency.EU:
            raise ValueError("Mistral profiles must declare EU data residency")
        if self.data_residency is DataResidency.EU and not self.allowed_endpoint_hosts:
            raise ValueError("EU profiles require an explicit deployment host allowlist")
        if self.provider is ProviderName.DEEPSEEK and any(
            item is not DataClassification.PUBLIC for item in self.allowed_data_classifications
        ):
            raise ValueError("DeepSeek is restricted to public documents")
        if self.provider is ProviderName.OLLAMA and self.data_residency is not DataResidency.LOCAL:
            raise ValueError("Ollama profiles must declare local data residency")
        return self


class ModelCatalog(StrictModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    default_profile: Identifier
    final_profile: Identifier
    profiles: list[ModelProfile] = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def catalog_is_complete(self) -> Self:
        profile_ids = [profile.profile_id for profile in self.profiles]
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("model profile IDs must be unique")
        by_id = {profile.profile_id: profile for profile in self.profiles}
        if self.default_profile not in by_id:
            raise ValueError("default_profile must reference an existing profile")
        if self.final_profile not in by_id:
            raise ValueError("final_profile must reference an existing profile")
        final = by_id[self.final_profile]
        if final.provider not in {ProviderName.OPENAI, ProviderName.MISTRAL}:
            raise ValueError("final_profile must reference an OpenAI or legacy Mistral profile")
        return self

    def get(self, profile_id: str) -> ModelProfile:
        for profile in self.profiles:
            if profile.profile_id == profile_id:
                return profile
        raise KeyError(f"unknown model profile: {profile_id}")


def load_model_catalog(path: str | Path) -> ModelCatalog:
    with Path(path).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    if not isinstance(payload, dict):
        raise ValueError("model catalog must be a YAML mapping")
    return ModelCatalog.model_validate(payload)


def effective_profile(profile: ModelProfile) -> ModelProfile:
    prefix = {
        ProviderName.OPENAI: "OPENAI",
        ProviderName.OLLAMA: "OLLAMA",
        ProviderName.DEEPSEEK: "DEEPSEEK",
        ProviderName.MISTRAL: "MISTRAL",
    }.get(profile.provider, "MODEL")
    values = profile.model_dump(mode="json")
    overrides = {
        "model_id": f"{prefix}_MODEL_ID",
        "requested_context_tokens": f"{prefix}_REQUESTED_CONTEXT_TOKENS",
        "input_token_budget": f"{prefix}_INPUT_TOKEN_BUDGET",
        "output_token_budget": f"{prefix}_OUTPUT_TOKEN_BUDGET",
        "reasoning_effort": f"{prefix}_REASONING_EFFORT",
        "timeout_seconds": "MODEL_REQUEST_TIMEOUT_SECONDS",
        "max_concurrency": "MODEL_MAX_CONCURRENCY",
        "max_retries": "MODEL_MAX_RETRIES",
    }
    for field, variable in overrides.items():
        value = os.getenv(variable) or os.getenv(
            {
                "input_token_budget": "MODEL_INPUT_TOKEN_BUDGET",
                "output_token_budget": "MODEL_OUTPUT_TOKEN_BUDGET",
            }.get(field, "")
        )
        if value:
            values[field] = value
    return ModelProfile.model_validate(values)


def select_profile(
    catalog: ModelCatalog,
    profile_id: str,
    classification: DataClassification,
) -> ModelProfile:
    """Select a profile only when its provider and residency policy permits the data."""

    profile = catalog.get(profile_id)
    if not profile.enabled:
        raise ValueError(f"model profile is disabled: {profile_id}")
    if classification not in profile.allowed_data_classifications:
        raise ValueError(f"profile {profile_id} does not allow {classification.value} documents")
    if classification is DataClassification.CONFIDENTIAL and profile.data_residency not in {
        DataResidency.EU,
        DataResidency.LOCAL,
    }:
        raise ValueError("confidential documents require EU or local processing")
    return effective_profile(profile)


def extraction_profile(
    catalog: ModelCatalog, classification: DataClassification = DataClassification.PUBLIC
) -> ModelProfile:
    profile = select_profile(catalog, "mistral_eu", classification)
    return profile.model_copy(
        update={
            "model_id": os.getenv("MISTRAL_EXTRACTION_MODEL_ID") or "mistral-ocr-latest",
            "endpoint_env": "MISTRAL_EXTRACTION_API_BASE_URL",
        }
    )


def resolve_endpoint(profile: ModelProfile, environment: Mapping[str, str]) -> str:
    """Validate the configured endpoint without sending a request or reading a key."""

    endpoint = environment.get(profile.endpoint_env, "").strip()
    parsed = urlsplit(endpoint)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("endpoint must have a host and no credentials, query, or fragment")
    if profile.data_residency is DataResidency.LOCAL:
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
            *profile.allowed_endpoint_hosts,
        }:
            raise ValueError("local inference requires a loopback HTTP(S) endpoint")
    elif parsed.scheme != "https":
        raise ValueError("remote inference requires HTTPS")
    if profile.allowed_endpoint_hosts and parsed.hostname not in profile.allowed_endpoint_hosts:
        raise ValueError("endpoint host is outside the profile's approved deployment allowlist")
    return endpoint.rstrip("/")
