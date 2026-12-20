"""Shared call, reservation, retry, cache, and usage-recording path."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from yaml import YAMLError

from agentic_doc_correction.adapters import HTTPModelProvider, ProviderFailure, normalize_usage
from agentic_doc_correction.config import ModelProfile, resolve_endpoint
from agentic_doc_correction.contracts import (
    ApplicationCacheInfo,
    BillingStatus,
    CacheStatus,
    CostBasis,
    CostBreakdown,
    ModelCallRecord,
    ModelCallStatus,
    ModelError,
    PricingSnapshot,
    PricingStatus,
    ProcessingSnapshot,
    ProviderName,
    TokenUsage,
    UsageBasis,
)
from agentic_doc_correction.persistence import (
    CacheRow,
    CallRow,
    Database,
    DocumentRow,
    JobRow,
    identifier,
    now,
)
from agentic_doc_correction.pricing import calculate_cost, load_pricing_catalog
from agentic_doc_correction.providers import ModelRequest, ModelResponse
from agentic_doc_correction.settings import Settings

_LOCAL_LOCK = threading.RLock()


class BudgetExceeded(RuntimeError):
    pass


class ProviderBusy(RuntimeError):
    pass


class ExtractionConfigurationError(ValueError):
    pass


def unknown_cost(reason: str) -> CostBreakdown:
    return CostBreakdown(known=False, basis=CostBasis.UNKNOWN, unknown_reason=reason)


def usage_basis_for(usage: TokenUsage) -> UsageBasis:
    if usage.input_tokens is not None and usage.output_tokens is not None:
        return UsageBasis.ACTUAL
    if usage.input_tokens is not None or usage.output_tokens is not None:
        return UsageBasis.PARTIAL
    return UsageBasis.UNAVAILABLE


def zero_cost(currency: str, basis: CostBasis) -> CostBreakdown:
    return CostBreakdown(
        known=True,
        basis=basis,
        currency=currency,
        input_cost=Decimal(0),
        cached_input_cost=Decimal(0),
        output_cost=Decimal(0),
        reasoning_cost=Decimal(0),
        total_cost=Decimal(0),
        hardware_cost_treatment="excluded"
        if basis is CostBasis.LOCAL_ZERO_API_SPEND
        else "not_applicable",
    )


class ModelGateway:
    def __init__(
        self, database: Database, settings: Settings, provider_factory: Any = HTTPModelProvider
    ) -> None:
        self.database, self.settings, self.provider_factory = database, settings, provider_factory

    def pricing(self, profile: ModelProfile) -> PricingSnapshot:
        catalog = load_pricing_catalog(self.settings.pricing_path)
        if profile.provider is ProviderName.OLLAMA:
            return PricingSnapshot(
                pricing_catalog_version=catalog.schema_version,
                provider=profile.provider,
                model_id=profile.model_id,
                status=PricingStatus.LOCAL_ZERO_API_SPEND,
                currency=self.settings.currency,
                effective_date=date(2026, 11, 29),
                source="Project local API-spend policy in docs/evaluation.md",
                input_per_million=Decimal(0),
                cached_input_per_million=Decimal(0),
                output_per_million=Decimal(0),
                reasoning_per_million=Decimal(0),
                hardware_cost_treatment="excluded",
            )
        try:
            return catalog.find(profile.provider, profile.model_id).snapshot(catalog.schema_version)
        except KeyError:
            return PricingSnapshot(
                pricing_catalog_version=catalog.schema_version,
                provider=profile.provider,
                model_id=profile.model_id,
                status="unknown",
                unknown_reason="No approved pricing snapshot for this exact model ID.",
            )

    def validation_outcome(self, call_id: str | None, outcome: str, detail: str = "") -> None:
        if not call_id:
            return
        with self.database.transaction() as session:
            row = session.get(CallRow, call_id)
            if row is not None:
                payload = dict(row.payload)
                payload["metadata"] = {
                    **payload.get("metadata", {}),
                    "validation_outcome": outcome,
                    "validation_detail": detail,
                }
                row.payload = payload

    def _reserve(
        self,
        job_id: str,
        profile: ModelProfile,
        amount: Decimal,
        pending: ModelCallRecord | None = None,
    ) -> None:
        with _LOCAL_LOCK, self.database.transaction() as session:
            if self.database.engine.dialect.name == "postgresql":
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                    {"key": "provider:" + profile.profile_id},
                )
            job = session.execute(
                select(JobRow).where(JobRow.id == job_id).with_for_update()
            ).scalar_one()
            if (
                profile.provider is not ProviderName.OLLAMA
                and job.currency != self.settings.currency
            ):
                raise BudgetExceeded(
                    "Run budget currency differs from the current backend currency. "
                    "Start a run with a matching budget before dispatch."
                )
            session.execute(
                select(DocumentRow).where(DocumentRow.id == job.document_id).with_for_update()
            ).scalar_one()
            document_jobs = list(
                session.scalars(select(JobRow).where(JobRow.document_id == job.document_id))
            )
            if any(
                row.currency != job.currency
                and Decimal(row.spent_amount) + Decimal(row.reserved_amount) > 0
                for row in document_jobs
            ):
                raise BudgetExceeded(
                    "Existing document charges or reservations use another currency. "
                    "Reconcile the document budget currency before dispatch."
                )
            outstanding = sum(
                (Decimal(row.spent_amount) + Decimal(row.reserved_amount) for row in document_jobs),
                Decimal(0),
            )
            if job.cancel_requested:
                raise InterruptedError("Cancellation requested at a safe call boundary.")
            if job.call_count >= self.settings.max_calls_per_run:
                raise BudgetExceeded("The configured model-call limit was reached.")
            if outstanding + amount > Decimal(job.budget_amount):
                raise BudgetExceeded(
                    "Document spend plus in-flight reservations exceeds its budget."
                )
            pending_calls = list(
                session.scalars(
                    select(CallRow).where(
                        CallRow.payload["status"].as_string() == "pending",
                        CallRow.payload["model_profile_id"].as_string() == profile.profile_id,
                    )
                )
            )
            if len(pending_calls) >= profile.max_concurrency:
                raise ProviderBusy("Waiting for the configured provider concurrency slot.")
            if pending is not None:
                session.add(
                    CallRow(
                        id=pending.call_id,
                        job_id=job_id,
                        document_id=pending.document_id,
                        payload=pending.model_dump(mode="json"),
                    )
                )
            job.reserved_amount = str(Decimal(job.reserved_amount) + amount)
            job.call_count += 1

    def _reserve_when_available(
        self,
        job_id: str,
        profile: ModelProfile,
        amount: Decimal,
        pending: ModelCallRecord,
        deadline: float,
    ) -> None:
        while True:
            if time.monotonic() >= deadline:
                raise BudgetExceeded("Execution-time budget expired waiting for a provider slot.")
            try:
                self._reserve(job_id, profile, amount, pending)
                return
            except ProviderBusy:
                time.sleep(0.2)

    def _record(
        self,
        record: ModelCallRecord,
        job_id: str,
        reservation: Decimal,
        response: ModelResponse | dict[str, Any] | None = None,
        cache_key: str | None = None,
    ) -> None:
        with _LOCAL_LOCK, self.database.transaction() as session:
            job = session.execute(
                select(JobRow).where(JobRow.id == job_id).with_for_update()
            ).scalar_one()
            existing = session.get(CallRow, record.call_id)
            if existing is not None and existing.payload.get("status") != "pending":
                if existing.payload != record.model_dump(mode="json"):
                    raise ValueError("a finalized model-call record cannot be overwritten")
                return
            if existing is None:
                session.add(
                    CallRow(
                        id=record.call_id,
                        document_id=record.document_id,
                        job_id=job_id,
                        payload=record.model_dump(mode="json"),
                    )
                )
            else:
                existing.payload = record.model_dump(mode="json")
            if record.cost.known:
                job.reserved_amount = str(
                    max(Decimal(0), Decimal(job.reserved_amount) - reservation)
                )
                job.spent_amount = str(
                    Decimal(job.spent_amount) + (record.cost.total_cost or Decimal(0))
                )
            if (
                response is not None
                and cache_key is not None
                and session.get(CacheRow, cache_key) is None
            ):
                insert = (
                    postgres_insert
                    if self.database.engine.dialect.name == "postgresql"
                    else sqlite_insert
                )
                session.execute(
                    insert(CacheRow)
                    .values(
                        key=cache_key,
                        call_id=record.call_id,
                        payload=response.model_dump(mode="json")
                        if isinstance(response, ModelResponse)
                        else response,
                    )
                    .on_conflict_do_nothing(index_elements=[CacheRow.key])
                )

    def complete(
        self,
        request: ModelRequest,
        profile: ModelProfile,
        processing: ProcessingSnapshot,
        *,
        repair_attempt: int = 0,
    ) -> ModelResponse:
        endpoint = resolve_endpoint(profile, os.environ)
        api_key = os.getenv(profile.api_key_env or "", "")
        if profile.api_key_env and not api_key:
            raise ValueError(f"Set the backend environment variable {profile.api_key_env}.")
        pricing = self.pricing(profile)
        cache_messages = [message.model_dump(mode="json") for message in request.messages]
        for message in cache_messages:
            if message["role"] == "user":
                try:
                    context = json.loads(message["content"])
                    context.pop("revision_id", None)
                    message["content"] = json.dumps(context, sort_keys=True)
                except (ValueError, AttributeError):
                    pass
        profile_settings = profile.model_dump(mode="json")
        if profile.reasoning_effort is None:
            # Preserve cache identities created before reasoning configuration existed.
            profile_settings.pop("reasoning_effort")
        cache_material = {
            "messages": cache_messages,
            "request_settings": {
                "temperature": request.temperature,
                "max_input_tokens": request.max_input_tokens,
                "max_output_tokens": request.max_output_tokens,
            },
            "profile": profile_settings,
            "prompt": processing.prompt_sha256,
            "schema": request.response_schema,
            "endpoint": endpoint,
            "document_content": request.metadata.get("document_sha256"),
            "schema_version": "1.0.0",
            "images": [
                hashlib.sha256(image.encode("ascii")).hexdigest()
                for image in request.metadata.get("images", [])
            ],
        }
        cache_key = hashlib.sha256(json.dumps(cache_material, sort_keys=True).encode()).hexdigest()
        with self.database.sessions() as session:
            cached = session.get(CacheRow, cache_key)
            cached_payload = cached.payload if cached else None
            cached_call_id = cached.call_id if cached else None
        if cached_payload is not None:
            response = ModelResponse.model_validate(cached_payload)
            record = self._call_record(
                request,
                profile,
                processing,
                pricing,
                now(),
                0,
                0,
                response.usage,
                UsageBasis.APPLICATION_CACHE_REUSE,
                zero_cost(self.settings.currency, CostBasis.APPLICATION_CACHE_REUSE),
                BillingStatus.APPLICATION_CACHE_REUSE,
                repair_attempt=repair_attempt,
                cache=ApplicationCacheInfo(
                    status=CacheStatus.HIT,
                    source_call_id=cached_call_id,
                    cache_key_sha256=cache_key,
                ),
            )
            self._record(record, request.workflow_run_id, Decimal(0))
            return response.model_copy(update={"ledger_call_id": record.call_id})
        if profile.provider is ProviderName.OLLAMA:
            reservation = Decimal(0)
        else:
            if pricing.status is PricingStatus.UNKNOWN:
                raise BudgetExceeded(
                    "Supply a sourced pricing snapshot before making budgeted remote calls."
                )
            if pricing.currency != self.settings.currency:
                raise BudgetExceeded(
                    "Pricing and document budget currencies differ. Configure a matching budget."
                )
            input_rate = max(
                pricing.input_per_million or Decimal(0),
                pricing.cached_input_per_million or Decimal(0),
            )
            reservation = (
                Decimal(request.max_input_tokens) * input_rate
                + Decimal(request.max_output_tokens) * (pricing.output_per_million or Decimal(0))
            ) / Decimal(1000000)
        provider = self.provider_factory(profile, endpoint, api_key)
        deadline = request.metadata.get(
            "deadline_monotonic", time.monotonic() + self.settings.max_run_seconds
        )
        for attempt in range(profile.max_retries + 1):
            start, monotonic = now(), time.monotonic()
            pending = self._call_record(
                request,
                profile,
                processing,
                pricing,
                start,
                0,
                attempt,
                TokenUsage(),
                UsageBasis.UNAVAILABLE,
                unknown_cost("Request is in flight or awaits reconciliation."),
                BillingStatus.UNKNOWN,
                cache=ApplicationCacheInfo(status=CacheStatus.MISS, cache_key_sha256=cache_key),
            )
            pending = pending.model_copy(
                update={"status": ModelCallStatus.PENDING, "completed_at": None}
            )
            with self.database.sessions() as session:
                previous_pending = list(
                    session.scalars(
                        select(CallRow).where(
                            CallRow.job_id == request.workflow_run_id,
                            CallRow.payload["status"].as_string() == "pending",
                        )
                    )
                )
            if previous_pending:
                raise BudgetExceeded(
                    "A previous request outcome is unknown. Its reservation is retained for "
                    "reconciliation."
                )
            self._reserve_when_available(
                request.workflow_run_id, profile, reservation, pending, deadline
            )
            try:
                response = asyncio.run(
                    asyncio.wait_for(
                        provider.complete(request), max(0.001, deadline - time.monotonic())
                    )
                )
            except ProviderFailure as error:
                try:
                    usage = normalize_usage(profile.provider, error.usage)
                except ValueError:
                    usage = TokenUsage(provider_raw_usage=error.usage)
                basis = usage_basis_for(usage)
                cost = calculate_cost(usage, pricing, basis)
                record = self._call_record(
                    request,
                    profile,
                    processing,
                    pricing,
                    start,
                    int((time.monotonic() - monotonic) * 1000),
                    attempt,
                    usage,
                    basis,
                    cost,
                    BillingStatus.LOCAL_ZERO_API_SPEND
                    if profile.provider is ProviderName.OLLAMA
                    else (BillingStatus.BILLED if cost.known else BillingStatus.UNKNOWN),
                    error=ModelError(
                        code=error.code, message=str(error), retriable=error.retriable
                    ),
                    repair_attempt=repair_attempt,
                )
                record = record.model_copy(update={"call_id": pending.call_id})
                self._record(record, request.workflow_run_id, reservation)
                if not error.retriable or attempt == profile.max_retries:
                    raise
                time.sleep(min(2**attempt, 8))
                continue
            except Exception as error:
                local = profile.provider is ProviderName.OLLAMA
                timed_out = isinstance(error, TimeoutError)
                record = pending.model_copy(
                    update={
                        "status": ModelCallStatus.FAILED,
                        "completed_at": datetime.now(UTC),
                        "cost": zero_cost(self.settings.currency, CostBasis.LOCAL_ZERO_API_SPEND)
                        if local
                        else pending.cost,
                        "billing_status": BillingStatus.LOCAL_ZERO_API_SPEND
                        if local
                        else BillingStatus.UNKNOWN,
                        "error": ModelError(
                            code="execution_time_limit" if timed_out else "invalid_provider_result",
                            message="The execution-time limit interrupted the request."
                            if timed_out
                            else "Provider response could not be normalized.",
                            retriable=False,
                        ),
                    }
                )
                self._record(record, request.workflow_run_id, reservation)
                if timed_out:
                    raise BudgetExceeded(
                        "The model request reached the run execution-time limit."
                    ) from error
                raise ProviderFailure("invalid_provider_result", retriable=False) from error
            basis = usage_basis_for(response.usage)
            cost = calculate_cost(response.usage, pricing, basis)
            billing = (
                BillingStatus.LOCAL_ZERO_API_SPEND
                if profile.provider is ProviderName.OLLAMA
                else (BillingStatus.BILLED if cost.known else BillingStatus.UNKNOWN)
            )
            record = self._call_record(
                request,
                profile,
                processing,
                pricing,
                start,
                int((time.monotonic() - monotonic) * 1000),
                attempt,
                response.usage,
                basis,
                cost,
                billing,
                provider_request_id=response.provider_request_id,
                repair_attempt=repair_attempt,
                cache=ApplicationCacheInfo(status=CacheStatus.MISS, cache_key_sha256=cache_key),
            )
            record = record.model_copy(update={"call_id": pending.call_id})
            self._record(record, request.workflow_run_id, reservation, response, cache_key)
            return response.model_copy(update={"ledger_call_id": record.call_id})
        raise RuntimeError("provider retry loop exhausted")

    def _call_record(
        self,
        request: ModelRequest,
        profile: ModelProfile,
        processing: ProcessingSnapshot,
        pricing: PricingSnapshot,
        started_at: str,
        latency: int,
        attempt: int,
        usage: TokenUsage,
        usage_basis: UsageBasis,
        cost: CostBreakdown,
        billing: BillingStatus,
        *,
        repair_attempt: int = 0,
        cache: ApplicationCacheInfo | None = None,
        error: ModelError | None = None,
        provider_request_id: str | None = None,
        stage: str = "correction",
    ) -> ModelCallRecord:
        return ModelCallRecord(
            call_id=identifier("call"),
            workflow_run_id=request.workflow_run_id,
            node_id=request.node_id,
            document_id=request.document_id,
            input_revision_id=request.input_revision_id,
            stage=stage,
            provider=profile.provider,
            model_id=profile.model_id,
            model_profile_id=profile.profile_id,
            processing=processing,
            endpoint_label=profile.endpoint_env,
            provider_request_id=provider_request_id,
            started_at=started_at,
            completed_at=now(),
            latency_ms=latency,
            retry_count=attempt,
            repair_attempt_index=repair_attempt,
            status=ModelCallStatus.FAILED if error else ModelCallStatus.SUCCESS,
            usage_basis=usage_basis,
            usage=usage,
            pricing=pricing,
            cost=cost,
            billing_status=billing,
            cache=cache or ApplicationCacheInfo(),
            error=error,
            metadata={
                "temperature_requested": request.temperature,
                "temperature_applied": "provider_default"
                if profile.provider in {ProviderName.DEEPSEEK, ProviderName.OPENAI}
                else request.temperature,
                "reasoning_effort": profile.reasoning_effort,
                "window_id": request.metadata.get("window_id"),
                "token_estimation": request.metadata.get("token_estimation"),
                "output_limit": request.max_output_tokens,
            },
        )

    def extraction_setup(self, profile: ModelProfile) -> tuple[list[str], PricingSnapshot | None]:
        errors = []
        if not os.getenv(profile.api_key_env or "", "").strip():
            errors.append(
                f"Set {profile.api_key_env or 'MISTRAL_API_KEY'} on the backend "
                "to generate Markdown from the PDF."
            )
        if not os.getenv(profile.endpoint_env, "").strip():
            errors.append(f"Set {profile.endpoint_env} to the approved EU OCR endpoint.")
        else:
            try:
                resolve_endpoint(profile, os.environ)
            except ValueError as error:
                errors.append(f"Check {profile.endpoint_env}. {error}")
        pricing = None
        try:
            pricing = self.pricing(profile)
        except (OSError, ValueError, YAMLError):
            errors.append("Set PRICING_CONFIG_PATH to a valid pricing catalog.")
        else:
            if pricing.status is PricingStatus.UNKNOWN or pricing.per_page is None:
                errors.append(
                    "Configure a sourced per_page OCR price before starting budgeted extraction."
                )
            elif pricing.currency != self.settings.currency:
                errors.append("OCR price and document budget currencies must match.")
        return errors, pricing

    def extract(
        self,
        request: ModelRequest,
        profile: ModelProfile,
        processing: ProcessingSnapshot,
        pdf: bytes,
        page_count: int,
    ) -> dict[str, Any]:
        errors, pricing = self.extraction_setup(profile)
        if errors:
            raise ExtractionConfigurationError(" ".join(errors))
        key = os.getenv(profile.api_key_env or "", "")
        endpoint = resolve_endpoint(profile, os.environ)
        assert pricing is not None and pricing.per_page is not None
        reservation = pricing.per_page * page_count
        cache_key = hashlib.sha256(
            json.dumps(
                {
                    "stage": "extraction",
                    "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
                    "profile": profile.model_dump(mode="json"),
                    "processing": processing.model_dump(mode="json"),
                    "endpoint": endpoint,
                    "schema_version": "1.0.0",
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        with self.database.sessions() as session:
            cached = session.get(CacheRow, cache_key)
            cached_payload = cached.payload if cached is not None else None
            source_call_id = cached.call_id if cached is not None else None
            pending_call = session.scalar(
                select(CallRow).where(
                    CallRow.job_id == request.workflow_run_id,
                    CallRow.payload["status"].as_string() == "pending",
                )
            )
        if pending_call is not None:
            raise BudgetExceeded(
                "An interrupted OCR request has unknown billing and needs reconciliation."
            )
        if cached_payload is not None:
            record = self._call_record(
                request,
                profile,
                processing,
                pricing,
                now(),
                0,
                0,
                TokenUsage(provider_raw_usage=cached_payload.get("usage_info", {})),
                UsageBasis.APPLICATION_CACHE_REUSE,
                zero_cost(self.settings.currency, CostBasis.APPLICATION_CACHE_REUSE),
                BillingStatus.APPLICATION_CACHE_REUSE,
                stage="extraction",
                cache=ApplicationCacheInfo(
                    status=CacheStatus.HIT,
                    source_call_id=source_call_id,
                    cache_key_sha256=cache_key,
                ),
            )
            self._record(record, request.workflow_run_id, Decimal(0))
            return cached_payload
        provider = self.provider_factory(profile, endpoint, key)
        deadline = request.metadata.get(
            "deadline_monotonic", time.monotonic() + self.settings.max_run_seconds
        )
        for attempt in range(profile.max_retries + 1):
            started, monotonic = now(), time.monotonic()
            pending = self._call_record(
                request,
                profile,
                processing,
                pricing,
                started,
                0,
                attempt,
                TokenUsage(),
                UsageBasis.UNAVAILABLE,
                unknown_cost("OCR request awaits billing usage."),
                BillingStatus.UNKNOWN,
                stage="extraction",
                cache=ApplicationCacheInfo(status=CacheStatus.MISS, cache_key_sha256=cache_key),
            )
            pending = pending.model_copy(
                update={"status": ModelCallStatus.PENDING, "completed_at": None}
            )
            self._reserve_when_available(
                request.workflow_run_id, profile, reservation, pending, deadline
            )
            try:
                result = asyncio.run(
                    asyncio.wait_for(
                        provider.extract(pdf, profile.model_id),
                        max(0.001, deadline - time.monotonic()),
                    )
                )
            except ProviderFailure as error:
                record = self._call_record(
                    request,
                    profile,
                    processing,
                    pricing,
                    started,
                    int((time.monotonic() - monotonic) * 1000),
                    attempt,
                    TokenUsage(provider_raw_usage=error.usage),
                    UsageBasis.UNAVAILABLE,
                    unknown_cost("OCR billing is unknown after a failed request."),
                    BillingStatus.UNKNOWN,
                    error=ModelError(
                        code=error.code, message=str(error), retriable=error.retriable
                    ),
                    stage="extraction",
                )
                record = record.model_copy(update={"call_id": pending.call_id})
                self._record(record, request.workflow_run_id, reservation)
                if not error.retriable or attempt == profile.max_retries:
                    raise
                time.sleep(min(2**attempt, 8))
                continue
            except Exception as error:
                record = pending.model_copy(
                    update={
                        "status": ModelCallStatus.FAILED,
                        "completed_at": datetime.now(UTC),
                        "error": ModelError(
                            code="invalid_ocr_result",
                            message="OCR response could not be normalized.",
                            retriable=False,
                        ),
                    }
                )
                self._record(record, request.workflow_run_id, reservation)
                raise ProviderFailure("invalid_ocr_result", retriable=False) from error
            usage = result.get("usage_info") or {}
            pages = usage.get("pages_processed")
            cost = unknown_cost("The OCR provider omitted processed-page billing usage.")
            if isinstance(pages, int) and not isinstance(pages, bool) and pages >= 0:
                amount = pricing.per_page * pages
                cost = CostBreakdown(
                    known=True,
                    basis="actual",
                    currency=pricing.currency,
                    input_cost=amount,
                    cached_input_cost=Decimal(0),
                    output_cost=Decimal(0),
                    reasoning_cost=Decimal(0),
                    total_cost=amount,
                )
            record = self._call_record(
                request,
                profile,
                processing,
                pricing,
                started,
                int((time.monotonic() - monotonic) * 1000),
                attempt,
                TokenUsage(provider_raw_usage=usage),
                UsageBasis.ACTUAL if cost.known else UsageBasis.UNAVAILABLE,
                cost,
                BillingStatus.BILLED if cost.known else BillingStatus.UNKNOWN,
                stage="extraction",
            )
            record = record.model_copy(update={"call_id": pending.call_id})
            self._record(record, request.workflow_run_id, reservation, result, cache_key)
            return result
        raise RuntimeError("extraction retries exhausted")
