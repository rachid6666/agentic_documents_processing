"""Versioned pricing catalog and deterministic model-cost calculation."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import AwareDatetime, Field, model_validator

from agentic_doc_correction.contracts import (
    CostBasis,
    CostBreakdown,
    CurrencyCode,
    HardwareCostTreatment,
    ModelCallRecord,
    NonEmptyText,
    PricingSnapshot,
    PricingStatus,
    ProviderName,
    ReasoningTokenAccounting,
    SchemaVersion,
    StrictModel,
    TokenUsage,
    UsageBasis,
)

MILLION = Decimal("1000000")
COST_QUANTUM = Decimal("0.00000001")


class RateCard(StrictModel):
    input_per_million: Decimal = Field(ge=0)
    cached_input_per_million: Decimal | None = Field(default=None, ge=0)
    output_per_million: Decimal = Field(ge=0)
    reasoning_per_million: Decimal | None = Field(default=None, ge=0)
    per_page: Decimal | None = Field(default=None, ge=0)


class ModelPrice(StrictModel):
    provider: ProviderName
    model_id: NonEmptyText
    status: PricingStatus
    currency: CurrencyCode | None = None
    effective_date: date | None = None
    source: NonEmptyText | None = None
    rates: RateCard | None = None
    hardware_cost_treatment: HardwareCostTreatment = HardwareCostTreatment.NOT_APPLICABLE
    unknown_reason: NonEmptyText | None = None
    variant_id: str = "standard"
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None

    @model_validator(mode="after")
    def price_state_is_complete(self) -> Self:
        if self.status is PricingStatus.UNKNOWN:
            if not self.unknown_reason:
                raise ValueError("unknown price entries require unknown_reason")
            if self.rates is not None:
                raise ValueError("unknown price entries must not contain rates")
            return self

        if self.currency is None or self.effective_date is None or not self.source:
            raise ValueError("known/local prices require currency, effective_date, and source")
        if self.rates is None:
            raise ValueError("known/local prices require a rate card")
        if self.status is PricingStatus.LOCAL_ZERO_API_SPEND:
            values = (
                self.rates.input_per_million,
                self.rates.output_per_million,
                self.rates.cached_input_per_million,
                self.rates.reasoning_per_million,
            )
            if any(value not in {None, Decimal("0")} for value in values):
                raise ValueError("local zero API spend requires zero rates")
            if self.hardware_cost_treatment is not HardwareCostTreatment.EXCLUDED:
                raise ValueError("local prices must exclude hardware costs explicitly")
        return self

    def snapshot(self, catalog_version: str) -> PricingSnapshot:
        rates = self.rates
        return PricingSnapshot(
            pricing_catalog_version=catalog_version,
            provider=self.provider,
            model_id=self.model_id,
            status=self.status,
            currency=self.currency,
            effective_date=self.effective_date,
            source=self.source,
            input_per_million=rates.input_per_million if rates else None,
            cached_input_per_million=rates.cached_input_per_million if rates else None,
            output_per_million=rates.output_per_million if rates else None,
            reasoning_per_million=rates.reasoning_per_million if rates else None,
            per_page=rates.per_page if rates else None,
            variant_id=self.variant_id,
            valid_from=self.valid_from,
            valid_until=self.valid_until,
            hardware_cost_treatment=self.hardware_cost_treatment,
            unknown_reason=self.unknown_reason,
        )


class PricingCatalog(StrictModel):
    schema_version: SchemaVersion = "1.0.0"
    entries: list[ModelPrice] = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def entries_are_unique(self) -> Self:
        keys = [(entry.provider, entry.model_id, entry.variant_id) for entry in self.entries]
        if len(keys) != len(set(keys)):
            raise ValueError("provider/model price entries must be unique")
        return self

    def find(self, provider: ProviderName, model_id: str, at: datetime | None = None) -> ModelPrice:
        timestamp = at or datetime.now(UTC)
        matches = [
            entry
            for entry in self.entries
            if entry.provider is provider
            and entry.model_id == model_id
            and (entry.valid_from is None or entry.valid_from <= timestamp)
            and (entry.valid_until is None or timestamp < entry.valid_until)
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(
                "overlapping provider pricing variants require disjoint effective intervals"
            )
        raise KeyError(f"no pricing entry for {provider.value}/{model_id}")


def load_pricing_catalog(path: str | Path) -> PricingCatalog:
    with Path(path).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    if not isinstance(payload, dict):
        raise ValueError("pricing catalog must be a YAML mapping")
    return PricingCatalog.model_validate(payload)


def _unknown_cost(
    *,
    reason: str,
    hardware_cost_treatment: HardwareCostTreatment = HardwareCostTreatment.NOT_APPLICABLE,
) -> CostBreakdown:
    return CostBreakdown(
        known=False,
        basis=CostBasis.UNKNOWN,
        hardware_cost_treatment=hardware_cost_treatment,
        unknown_reason=reason,
    )


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(COST_QUANTUM, rounding=ROUND_HALF_UP)


def _zero_cost(currency: CurrencyCode | None, *, basis: CostBasis) -> CostBreakdown:
    if currency is None:
        return _unknown_cost(reason="zero-cost basis requires an accounting currency")
    zero = _quantize(Decimal("0"))
    return CostBreakdown(
        known=True,
        basis=basis,
        currency=currency,
        input_cost=zero,
        cached_input_cost=zero,
        output_cost=zero,
        reasoning_cost=zero,
        total_cost=zero,
        hardware_cost_treatment=(
            HardwareCostTreatment.EXCLUDED
            if basis is CostBasis.LOCAL_ZERO_API_SPEND
            else HardwareCostTreatment.NOT_APPLICABLE
        ),
    )


def calculate_cost(
    usage: TokenUsage,
    pricing: PricingSnapshot,
    usage_basis: UsageBasis,
) -> CostBreakdown:
    """Calculate API spend for a call without inventing provider rates."""

    if usage_basis is UsageBasis.APPLICATION_CACHE_REUSE:
        return _zero_cost(pricing.currency, basis=CostBasis.APPLICATION_CACHE_REUSE)
    if pricing.status is PricingStatus.UNKNOWN:
        return _unknown_cost(
            reason=pricing.unknown_reason or "provider pricing is unknown",
            hardware_cost_treatment=pricing.hardware_cost_treatment,
        )
    if pricing.status is PricingStatus.LOCAL_ZERO_API_SPEND:
        return _zero_cost(pricing.currency, basis=CostBasis.LOCAL_ZERO_API_SPEND)
    if usage_basis in {UsageBasis.UNAVAILABLE, UsageBasis.PARTIAL}:
        return _unknown_cost(
            reason="token usage is incomplete or unavailable",
            hardware_cost_treatment=pricing.hardware_cost_treatment,
        )
    if usage.input_tokens is None or usage.output_tokens is None:
        return _unknown_cost(
            reason="input and output token counts are required for a deterministic cost",
            hardware_cost_treatment=pricing.hardware_cost_treatment,
        )
    if pricing.input_per_million is None or pricing.output_per_million is None:
        return _unknown_cost(
            reason="input and output pricing rates are unavailable",
            hardware_cost_treatment=pricing.hardware_cost_treatment,
        )

    cached_tokens = usage.cached_input_tokens
    uncached_tokens = usage.uncached_input_tokens
    if cached_tokens is None and uncached_tokens is not None:
        cached_tokens = usage.input_tokens - uncached_tokens
    if cached_tokens is None:
        return _unknown_cost(reason="cached versus uncached input usage is unavailable")
    if uncached_tokens is None:
        uncached_tokens = usage.input_tokens - cached_tokens
    cached_rate = pricing.cached_input_per_million
    if cached_tokens and cached_rate is None:
        return _unknown_cost(reason="cached input tokens have no configured rate")
    cached_rate = cached_rate if cached_rate is not None else Decimal("0")

    reasoning_cost = Decimal("0")
    if usage.reasoning_tokens and usage.reasoning_accounting is ReasoningTokenAccounting.SEPARATE:
        if pricing.reasoning_per_million is None:
            return _unknown_cost(
                reason="separate reasoning tokens have no configured rate",
                hardware_cost_treatment=pricing.hardware_cost_treatment,
            )
        reasoning_cost = Decimal(usage.reasoning_tokens) * pricing.reasoning_per_million / MILLION

    input_cost = _quantize(Decimal(uncached_tokens) * pricing.input_per_million / MILLION)
    cached_input_cost = _quantize(Decimal(cached_tokens) * cached_rate / MILLION)
    output_cost = _quantize(Decimal(usage.output_tokens) * pricing.output_per_million / MILLION)
    reasoning_cost = _quantize(reasoning_cost)
    total = _quantize(input_cost + cached_input_cost + output_cost + reasoning_cost)
    basis = CostBasis.ACTUAL if usage_basis is UsageBasis.ACTUAL else CostBasis.ESTIMATED
    return CostBreakdown(
        known=True,
        basis=basis,
        currency=pricing.currency,
        input_cost=input_cost,
        cached_input_cost=cached_input_cost,
        output_cost=output_cost,
        reasoning_cost=reasoning_cost,
        total_cost=total,
        hardware_cost_treatment=pricing.hardware_cost_treatment,
    )


def record_cost(call: ModelCallRecord) -> CostBreakdown:
    """Recompute and compare the ledger cost for a recorded call."""

    if call.billing_status.value == "unknown":
        return _unknown_cost(reason=call.cost.unknown_reason or "billing status is unknown")
    calculated = calculate_cost(call.usage, call.pricing, call.usage_basis)
    if calculated != call.cost:
        raise ValueError("recorded cost does not match usage and pricing snapshot")
    return calculated
