from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from agentic_doc_correction.config import (
    DataClassification,
    ModelProfile,
    effective_profile,
    load_model_catalog,
    resolve_endpoint,
    select_profile,
)

ROOT = Path(__file__).resolve().parents[1]


def test_default_catalog() -> None:
    catalog = load_model_catalog(ROOT / "config/models.example.yaml")
    assert catalog.default_profile == "openai"
    assert catalog.get(catalog.final_profile).provider.value == "openai"
    profile = select_profile(catalog, "deepseek_public", DataClassification.PUBLIC)
    assert (
        profile.input_token_budget + profile.output_token_budget <= profile.requested_context_tokens
    )


@pytest.mark.parametrize(
    "classification", [DataClassification.INTERNAL, DataClassification.CONFIDENTIAL]
)
def test_deepseek_public_only(classification: DataClassification) -> None:
    catalog = load_model_catalog(ROOT / "config/models.example.yaml")
    with pytest.raises(ValueError, match="does not allow"):
        select_profile(catalog, "deepseek_public", classification)


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://api.mistral.ai/v1",
        "https://api.us.mistral.ai/v1",
        "http://api.eu.mistral.ai/v1",
        "",
        "https://user:secret@api.eu.mistral.ai",
    ],
)
def test_mistral_endpoint_preflight_rejects_invalid_deployment(endpoint: str) -> None:
    profile = load_model_catalog(ROOT / "config/models.example.yaml").get("mistral_eu")
    with pytest.raises(ValueError):
        resolve_endpoint(profile, {profile.endpoint_env: endpoint})


def test_explicit_eu_and_local_endpoints() -> None:
    catalog = load_model_catalog(ROOT / "config/models.example.yaml")
    eu = catalog.get("mistral_eu")
    local = catalog.get("qwen_local")
    assert resolve_endpoint(eu, {eu.endpoint_env: "https://api.eu.mistral.ai/v1/"}).endswith("/v1")
    assert resolve_endpoint(local, {local.endpoint_env: "http://127.0.0.1:11434"})
    with pytest.raises(ValueError, match="loopback"):
        resolve_endpoint(local, {local.endpoint_env: "http://external.example:11434"})


def test_profile_budgets_and_residency() -> None:
    profile = load_model_catalog(ROOT / "config/models.example.yaml").get("qwen_local")
    payload = profile.model_dump(mode="json")
    payload["input_token_budget"] = profile.requested_context_tokens
    with pytest.raises(ValidationError, match="budgets"):
        ModelProfile.model_validate(payload)
    payload = profile.model_dump(mode="json")
    payload["data_residency"] = "public_only"
    with pytest.raises(ValidationError, match="local data residency"):
        ModelProfile.model_validate(payload)


def test_openai_configuration_and_environment_override(monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = load_model_catalog(ROOT / "config/models.example.yaml")
    profile = catalog.get("openai")
    assert profile.api_key_env == "OPENAI_API_KEY"
    assert profile.reasoning_effort == "none"
    assert resolve_endpoint(profile, {profile.endpoint_env: "https://api.openai.com/v1"})
    with pytest.raises(ValueError, match="allowlist"):
        resolve_endpoint(profile, {profile.endpoint_env: "https://other.example/v1"})
    with pytest.raises(ValueError, match="does not allow"):
        select_profile(catalog, "openai", DataClassification.CONFIDENTIAL)
    monkeypatch.setenv("OPENAI_MODEL_ID", "configured-openai-model")
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "low")
    configured = effective_profile(profile)
    assert configured.model_id == "configured-openai-model"
    assert configured.reasoning_effort == "low"
