"""Model call, token usage, pricing, and cost contracts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Self

from pydantic import AwareDatetime, Field, model_validator

from agentic_doc_correction.contracts.common import (
    BillingStatus,
    CacheStatus,
    CostBasis,
    CurrencyCode,
    HardwareCostTreatment,
    Identifier,
    ModelCallStage,
    ModelCallStatus,
    NonEmptyText,
    PricingStatus,
    ProviderName,
    ReasoningTokenAccounting,
    Sha256,
    StrictModel,
    UsageBasis,
)
from agentic_doc_correction.contracts.document import ProcessingSnapshot


class PricingSnapshot(StrictModel):
    pricing_catalog_version: NonEmptyText
    provider: ProviderName
    model_id: NonEmptyText
    status: PricingStatus
    currency: CurrencyCode | None = None
    effective_date: date | None = None
    source: NonEmptyText | None = None
    input_per_million: Decimal | None = Field(default=None, ge=0)
    cached_input_per_million: Decimal | None = Field(default=None, ge=0)
    output_per_million: Decimal | None = Field(default=None, ge=0)
    reasoning_per_million: Decimal | None = Field(default=None, ge=0)
    per_page: Decimal | None = Field(default=None, ge=0)
    variant_id: str = "standard"
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    hardware_cost_treatment: HardwareCostTreatment = HardwareCostTreatment.NOT_APPLICABLE
    unknown_reason: NonEmptyText | None = None

    @model_validator(mode="after")
    def pricing_state_is_complete(self) -> Self:
        rate_values = (
            self.input_per_million,
            self.cached_input_per_million,
            self.output_per_million,
            self.reasoning_per_million,
            self.per_page,
        )
        if self.status is PricingStatus.UNKNOWN:
            if not self.unknown_reason:
                raise ValueError("unknown pricing requires unknown_reason")
            if any(value is not None for value in rate_values):
                raise ValueError("unknown pricing must not invent rates")
            if self.hardware_cost_treatment is not HardwareCostTreatment.NOT_APPLICABLE:
                raise ValueError("unknown remote pricing cannot set a hardware-cost treatment")
            return self

        if self.currency is None or self.effective_date is None or not self.source:
            raise ValueError("known or local pricing requires currency, effective_date, and source")
        if self.input_per_million is None or self.output_per_million is None:
            raise ValueError("known or local pricing requires input and output rates")
        if self.status is PricingStatus.LOCAL_ZERO_API_SPEND:
            if self.provider is not ProviderName.OLLAMA:
                raise ValueError("local pricing requires the Ollama provider")
            if any(rate not in {None, Decimal("0")} for rate in rate_values):
                raise ValueError("local zero-cost pricing must use zero rates")
            if self.hardware_cost_treatment is not HardwareCostTreatment.EXCLUDED:
                raise ValueError("local pricing must record that hardware costs are excluded")
        return self


class TokenUsage(StrictModel):
    input_tokens: int | None = Field(default=None, ge=0)
    cached_input_tokens: int | None = Field(default=None, ge=0)
    uncached_input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    reasoning_accounting: ReasoningTokenAccounting = ReasoningTokenAccounting.NOT_REPORTED
    provider_raw_usage: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def token_parts_are_consistent(self) -> Self:
        if self.input_tokens is not None:
            if (
                self.cached_input_tokens is not None
                and self.cached_input_tokens > self.input_tokens
            ):
                raise ValueError("cached_input_tokens cannot exceed input_tokens")
            if self.uncached_input_tokens is not None and (
                self.uncached_input_tokens > self.input_tokens
            ):
                raise ValueError("uncached_input_tokens cannot exceed input_tokens")
            if (
                self.cached_input_tokens is not None
                and self.uncached_input_tokens is not None
                and self.cached_input_tokens + self.uncached_input_tokens != self.input_tokens
            ):
                raise ValueError("cached plus uncached input tokens must equal input_tokens")
        if (
            self.reasoning_accounting is ReasoningTokenAccounting.INCLUDED_IN_OUTPUT
            and self.reasoning_tokens is not None
            and self.output_tokens is not None
            and self.reasoning_tokens > self.output_tokens
        ):
            raise ValueError("reasoning_tokens cannot exceed output_tokens when included in output")
        return self


class CostBreakdown(StrictModel):
    known: bool
    basis: CostBasis
    currency: CurrencyCode | None = None
    input_cost: Decimal | None = Field(default=None, ge=0)
    cached_input_cost: Decimal | None = Field(default=None, ge=0)
    output_cost: Decimal | None = Field(default=None, ge=0)
    reasoning_cost: Decimal | None = Field(default=None, ge=0)
    total_cost: Decimal | None = Field(default=None, ge=0)
    hardware_cost_treatment: HardwareCostTreatment = HardwareCostTreatment.NOT_APPLICABLE
    unknown_reason: str | None = None

    @model_validator(mode="after")
    def cost_state_is_complete(self) -> Self:
        if self.known:
            if self.basis is CostBasis.UNKNOWN or self.unknown_reason is not None:
                raise ValueError("known costs cannot have an unknown basis or reason")
            if self.currency is None or self.total_cost is None:
                raise ValueError("known costs require currency and total_cost")
            parts = (
                self.input_cost,
                self.cached_input_cost,
                self.output_cost,
                self.reasoning_cost,
            )
            if any(value is None for value in parts):
                raise ValueError("known costs require every cost component")
            if (
                sum((value for value in parts if value is not None), Decimal("0"))
                != self.total_cost
            ):
                raise ValueError("cost components must add up to total_cost")
        else:
            if self.basis is not CostBasis.UNKNOWN or not self.unknown_reason:
                raise ValueError("unknown costs require an unknown basis and reason")
            if any(
                value is not None
                for value in (
                    self.input_cost,
                    self.cached_input_cost,
                    self.output_cost,
                    self.reasoning_cost,
                    self.total_cost,
                )
            ):
                raise ValueError("unknown costs cannot contain invented cost components")
        if self.basis in {
            CostBasis.LOCAL_ZERO_API_SPEND,
            CostBasis.APPLICATION_CACHE_REUSE,
        } and self.total_cost != Decimal("0"):
            raise ValueError("local and cache-reuse costs must have zero API spend")
        if (
            self.basis is CostBasis.LOCAL_ZERO_API_SPEND
            and self.hardware_cost_treatment is not HardwareCostTreatment.EXCLUDED
        ):
            raise ValueError("local costs must explicitly exclude hardware costs")
        return self


class ApplicationCacheInfo(StrictModel):
    status: CacheStatus = CacheStatus.NOT_APPLICABLE
    cache_key_sha256: Sha256 | None = None
    source_call_id: Identifier | None = None

    @model_validator(mode="after")
    def hit_has_origin(self) -> Self:
        if self.status is CacheStatus.HIT and self.source_call_id is None:
            raise ValueError("application cache hits require source_call_id")
        return self


class ModelError(StrictModel):
    code: NonEmptyText
    message: NonEmptyText
    retriable: bool = False


class ModelCallRecord(StrictModel):
    call_id: Identifier
    workflow_run_id: Identifier
    node_id: Identifier
    document_id: Identifier
    input_revision_id: Identifier | None = None
    output_revision_id: Identifier | None = None
    stage: ModelCallStage
    provider: ProviderName
    model_id: NonEmptyText
    model_profile_id: Identifier
    processing: ProcessingSnapshot
    endpoint_label: NonEmptyText
    provider_request_id: str | None = None
    started_at: AwareDatetime
    completed_at: AwareDatetime | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0)
    repair_attempt_index: int = Field(default=0, ge=0)
    status: ModelCallStatus
    usage_basis: UsageBasis
    usage: TokenUsage
    pricing: PricingSnapshot
    cost: CostBreakdown
    billing_status: BillingStatus
    cache: ApplicationCacheInfo = Field(default_factory=ApplicationCacheInfo)
    error: ModelError | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def call_state_is_consistent(self) -> Self:
        if (self.pricing.provider, self.pricing.model_id) != (self.provider, self.model_id):
            raise ValueError("pricing snapshot must match the called provider and model")
        if (
            self.processing.provider,
            self.processing.model_id,
            self.processing.model_profile_id,
        ) != (self.provider, self.model_id, self.model_profile_id):
            raise ValueError("processing snapshot must match the called model profile")
        if self.stage is not ModelCallStage.EXTRACTION and self.input_revision_id is None:
            raise ValueError("correction, evaluation, and graphify calls require input_revision_id")
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("completed_at cannot precede started_at")
        if self.status is ModelCallStatus.SUCCESS and self.completed_at is None:
            raise ValueError("successful calls require completed_at")
        if self.status is ModelCallStatus.FAILED and self.error is None:
            raise ValueError("failed calls require an error record")
        if self.status is ModelCallStatus.SUCCESS and self.error is not None:
            raise ValueError("successful calls cannot include an error record")

        if self.billing_status is BillingStatus.UNKNOWN and self.cost.known:
            raise ValueError("unknown billing cannot have a known cost")
        if self.cache.status is CacheStatus.HIT:
            if self.usage_basis is not UsageBasis.APPLICATION_CACHE_REUSE:
                raise ValueError("cache hits require application-cache-reuse usage")
            if self.billing_status is not BillingStatus.APPLICATION_CACHE_REUSE:
                raise ValueError("application cache hits must use application-cache billing")
            if self.cost.basis is not CostBasis.APPLICATION_CACHE_REUSE:
                raise ValueError("application cache hits must use the application-cache cost basis")
            if self.cost.total_cost != Decimal("0"):
                raise ValueError("application cache hits must have zero incremental cost")
        elif self.billing_status is BillingStatus.APPLICATION_CACHE_REUSE:
            raise ValueError("application-cache billing requires a cache hit")
        if self.billing_status is BillingStatus.LOCAL_ZERO_API_SPEND:
            if self.provider is not ProviderName.OLLAMA:
                raise ValueError("local zero API spend is currently valid only for Ollama calls")
            if self.cost.basis is not CostBasis.LOCAL_ZERO_API_SPEND:
                raise ValueError("local calls require local-zero cost basis")
            if self.cost.total_cost != Decimal("0"):
                raise ValueError("local calls must record zero API spend")
        return self
