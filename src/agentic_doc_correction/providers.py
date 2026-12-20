"""Provider-independent requests and normalized responses for the correction graph."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol

from pydantic import Field

from agentic_doc_correction.contracts import (
    Identifier,
    ModelCallRecord,
    NonEmptyText,
    StrictModel,
    TokenUsage,
)


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ProviderMessage(StrictModel):
    role: MessageRole
    content: str


class ModelRequest(StrictModel):
    call_id: Identifier
    workflow_run_id: Identifier
    node_id: Identifier
    document_id: Identifier
    input_revision_id: Identifier
    model_profile_id: Identifier
    messages: list[ProviderMessage] = Field(min_length=1)
    response_schema: dict[str, Any] | None = None
    max_input_tokens: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)
    temperature: float = Field(default=0.0, ge=0, le=2)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelResponse(StrictModel):
    output_text: NonEmptyText
    usage: TokenUsage
    provider_request_id: str | None = None
    ledger_call_id: str | None = None
    raw_response: dict[str, Any] = Field(default_factory=dict)


class ModelProvider(Protocol):
    """Concrete adapters own SDK details; callers receive normalized responses only."""

    async def complete(self, request: ModelRequest) -> ModelResponse:
        """Execute one bounded model request."""


class UsageRecorder(Protocol):
    """Single persistence path for extraction and correction cost accounting."""

    def record(self, call: ModelCallRecord) -> None:
        """Persist one normalized model call and its pricing snapshot."""
