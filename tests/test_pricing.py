from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agentic_doc_correction.contracts import (
    ModelCallRecord,
    PricingSnapshot,
    TokenUsage,
    UsageBasis,
)
from agentic_doc_correction.pricing import calculate_cost, load_pricing_catalog, record_cost

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def call_payload() -> dict[str, Any]:
    return json.loads((ROOT / "examples/model-call-record.json").read_text(encoding="utf-8"))


def test_known_price_and_included_reasoning(call_payload: dict[str, Any]) -> None:
    call = ModelCallRecord.model_validate(call_payload)
    cost = record_cost(call)
    assert cost.total_cost == Decimal("0.0184")
    assert cost.reasoning_cost == 0


def test_zero_cached_rate_stays_zero(call_payload: dict[str, Any]) -> None:
    call_payload["pricing"]["cached_input_per_million"] = "0"
    pricing = PricingSnapshot.model_validate(call_payload["pricing"])
    usage = TokenUsage.model_validate(call_payload["usage"])
    cost = calculate_cost(usage, pricing, UsageBasis.ACTUAL)
    assert cost.cached_input_cost == 0
    assert cost.total_cost == Decimal("0.018")


def test_separate_reasoning_is_charged_once(call_payload: dict[str, Any]) -> None:
    call_payload["usage"]["reasoning_accounting"] = "separate"
    call_payload["pricing"]["reasoning_per_million"] = "5"
    cost = calculate_cost(
        TokenUsage.model_validate(call_payload["usage"]),
        PricingSnapshot.model_validate(call_payload["pricing"]),
        UsageBasis.ACTUAL,
    )
    assert cost.reasoning_cost == Decimal("0.0005")
    assert cost.total_cost == Decimal("0.0189")


@pytest.mark.parametrize(
    "kind",
    [
        "missing_cached_rate",
        "missing_split",
        "partial",
        "unavailable",
        "missing_output",
        "reasoning_rate",
    ],
)
def test_incomplete_billing_is_unknown(call_payload: dict[str, Any], kind: str) -> None:
    basis = UsageBasis.ACTUAL
    if kind == "missing_cached_rate":
        call_payload["pricing"]["cached_input_per_million"] = None
    elif kind == "missing_split":
        call_payload["usage"]["cached_input_tokens"] = None
        call_payload["usage"]["uncached_input_tokens"] = None
    elif kind == "partial":
        basis = UsageBasis.PARTIAL
    elif kind == "unavailable":
        basis = UsageBasis.UNAVAILABLE
    elif kind == "missing_output":
        call_payload["usage"]["output_tokens"] = None
    else:
        call_payload["usage"]["reasoning_accounting"] = "separate"
        call_payload["pricing"]["reasoning_per_million"] = None
    cost = calculate_cost(
        TokenUsage.model_validate(call_payload["usage"]),
        PricingSnapshot.model_validate(call_payload["pricing"]),
        basis,
    )
    assert cost.known is False
    assert cost.total_cost is None
    assert cost.unknown_reason


def test_uncached_only_usage_derives_cache_split(call_payload: dict[str, Any]) -> None:
    call_payload["usage"]["cached_input_tokens"] = None
    usage = TokenUsage.model_validate(call_payload["usage"])
    cost = calculate_cost(
        usage, PricingSnapshot.model_validate(call_payload["pricing"]), UsageBasis.ESTIMATED
    )
    assert cost.total_cost == Decimal("0.0184")
    assert cost.basis.value == "estimated"


@pytest.mark.parametrize(
    "filename", ["model-call-record.local.json", "model-call-record.failed.json"]
)
def test_local_and_failed_examples(filename: str) -> None:
    call = ModelCallRecord.model_validate_json(
        (ROOT / "examples" / filename).read_text(encoding="utf-8")
    )
    if call.provider.value == "ollama":
        assert record_cost(call).total_cost == 0
        assert call.cost.hardware_cost_treatment.value == "excluded"
    else:
        assert call.cost.total_cost is None
        assert call.billing_status.value == "unknown"
        assert call.error


def test_application_cache_has_zero_incremental_spend(call_payload: dict[str, Any]) -> None:
    pricing = PricingSnapshot.model_validate(call_payload["pricing"])
    cost = calculate_cost(TokenUsage(), pricing, UsageBasis.APPLICATION_CACHE_REUSE)
    call_payload.update(
        usage_basis="application_cache_reuse",
        billing_status="application_cache_reuse",
        cache={"status": "hit", "source_call_id": "call_original"},
        cost=cost.model_dump(mode="json"),
    )
    call = ModelCallRecord.model_validate(call_payload)
    assert record_cost(call).total_cost == 0


@pytest.mark.parametrize(
    "change",
    [
        {"input_tokens": -1},
        {"uncached_input_tokens": 1001},
        {"cached_input_tokens": 1001},
        {"uncached_input_tokens": 700},
        {"reasoning_tokens": 501},
    ],
)
def test_invalid_usage_counts(call_payload: dict[str, Any], change: dict[str, Any]) -> None:
    call_payload["usage"].update(change)
    with pytest.raises(ValidationError):
        ModelCallRecord.model_validate(call_payload)


def test_pricing_provider_identity_must_match(call_payload: dict[str, Any]) -> None:
    call_payload["pricing"]["provider"] = "deepseek"
    with pytest.raises(ValidationError, match="pricing snapshot"):
        ModelCallRecord.model_validate(call_payload)


def test_catalog_unknown_prices_are_explicit() -> None:
    catalog = load_pricing_catalog(ROOT / "config/pricing.yaml")
    for entry in catalog.entries:
        snapshot = entry.snapshot(catalog.schema_version)
        if entry.provider.value == "openai":
            assert snapshot.status.value == "known" and snapshot.currency == "USD"
            assert snapshot.input_per_million == Decimal("0.75")
            assert snapshot.cached_input_per_million == Decimal("0.075")
            assert snapshot.output_per_million == Decimal("4.50")
            assert snapshot.source and "developers.openai.com" in snapshot.source
        elif entry.provider.value != "ollama":
            assert snapshot.status.value == "unknown"
            assert snapshot.input_per_million is None
            assert snapshot.unknown_reason
