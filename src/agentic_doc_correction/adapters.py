"""HTTP adapters for OpenAI, DeepSeek, Ollama, and legacy Mistral APIs."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from agentic_doc_correction.config import ModelProfile
from agentic_doc_correction.contracts import ProviderName, TokenUsage
from agentic_doc_correction.providers import ModelRequest, ModelResponse


class ProviderFailure(RuntimeError):
    def __init__(self, code: str, *, retriable: bool, usage: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retriable = retriable
        self.usage = usage or {}


def normalize_usage(provider: ProviderName, raw: dict[str, Any]) -> TokenUsage:
    if provider is ProviderName.OLLAMA:
        total, output = raw.get("prompt_eval_count"), raw.get("eval_count")
        cached = raw.get("prompt_eval_cached_count")
        return TokenUsage(
            input_tokens=total,
            output_tokens=output,
            cached_input_tokens=cached,
            uncached_input_tokens=total - cached
            if total is not None and cached is not None
            else None,
            provider_raw_usage=raw,
        )
    details = raw.get("prompt_tokens_details") or {}
    output_details = raw.get("completion_tokens_details") or {}
    total = raw.get("prompt_tokens")
    cached = raw.get("prompt_cache_hit_tokens", details.get("cached_tokens"))
    uncached = raw.get("prompt_cache_miss_tokens")
    if total is not None and cached is not None and uncached is None:
        uncached = total - cached
    reasoning = output_details.get("reasoning_tokens")
    return TokenUsage(
        input_tokens=total,
        output_tokens=raw.get("completion_tokens"),
        cached_input_tokens=cached,
        uncached_input_tokens=uncached,
        reasoning_tokens=reasoning,
        reasoning_accounting="included_in_output" if reasoning is not None else "not_reported",
        provider_raw_usage=raw,
    )


class HTTPModelProvider:
    def __init__(
        self,
        profile: ModelProfile,
        endpoint: str,
        api_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.profile, self.endpoint, self.api_key = profile, endpoint, api_key
        self.transport = transport

    async def complete(self, request: ModelRequest) -> ModelResponse:
        messages = [message.model_dump(mode="json") for message in request.messages]
        images = request.metadata.get("images", [])
        if images and self.profile.supports_vision:
            if self.profile.provider is ProviderName.OLLAMA:
                messages[-1]["images"] = images
            else:
                messages[-1]["content"] = [
                    {"type": "text", "text": messages[-1]["content"]},
                    *[
                        {
                            "type": "image_url",
                            "image_url": {"url": "data:image/png;base64," + image},
                        }
                        for image in images
                    ],
                ]
        body: dict[str, Any] = {
            "model": self.profile.model_id,
            "messages": messages,
            "stream": False,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        if self.profile.provider is ProviderName.OLLAMA:
            path = "/api/chat"
            body.update(
                format=request.response_schema or "json",
                think=False,
                options={
                    "num_ctx": self.profile.requested_context_tokens,
                    "num_predict": request.max_output_tokens,
                    "temperature": request.temperature,
                },
            )
        else:
            path = "/chat/completions"
            body["response_format"] = {"type": "json_object"}
            if self.profile.provider is ProviderName.OPENAI:
                body.update(
                    max_completion_tokens=request.max_output_tokens,
                    store=False,
                    service_tier="default",
                )
                if self.profile.reasoning_effort is not None:
                    body["reasoning_effort"] = self.profile.reasoning_effort
            else:
                body["max_tokens"] = request.max_output_tokens
            if self.profile.provider is ProviderName.DEEPSEEK:
                body["thinking"] = {"type": "disabled"}
            elif self.profile.provider is not ProviderName.OPENAI:
                body["temperature"] = request.temperature
        payload = await self._post(path, body, headers)
        if self.profile.provider is ProviderName.OLLAMA:
            if payload.get("done_reason") == "length":
                raise ProviderFailure("output_limit", retriable=False, usage=payload)
            text = payload.get("message", {}).get("content", "")
            usage = normalize_usage(
                self.profile.provider,
                {
                    key: value
                    for key, value in payload.items()
                    if key not in {"message", "model", "created_at"}
                },
            )
        else:
            choice = payload.get("choices", [{}])[0]
            if choice.get("finish_reason") == "length":
                raise ProviderFailure(
                    "output_limit", retriable=False, usage=payload.get("usage", {})
                )
            if choice.get("finish_reason") == "content_filter" or choice.get("message", {}).get(
                "refusal"
            ):
                raise ProviderFailure(
                    "model_refusal", retriable=False, usage=payload.get("usage", {})
                )
            text = choice.get("message", {}).get("content", "")
            usage = normalize_usage(self.profile.provider, payload.get("usage", {}))
        if not isinstance(text, str) or not text.strip():
            raise ProviderFailure("empty_output", retriable=False, usage=usage.provider_raw_usage)
        return ModelResponse(
            output_text=text,
            usage=usage,
            provider_request_id=payload.get("id"),
            raw_response={
                "model": payload.get("model"),
                "done": payload.get("done"),
                "service_tier": payload.get("service_tier"),
            },
        )

    async def _post(
        self, path: str, body: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=self.profile.timeout_seconds,
                transport=self.transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    self.endpoint.rstrip("/") + path, json=body, headers=headers
                )
                if response.status_code >= 400:
                    try:
                        usage = response.json().get("usage", {})
                    except (ValueError, AttributeError):
                        usage = {}
                    raise ProviderFailure(
                        f"http_{response.status_code}",
                        retriable=response.status_code in {408, 429, 500, 502, 503, 504},
                        usage=usage,
                    )
                if 300 <= response.status_code < 400:
                    raise ProviderFailure("redirect_refused", retriable=False)
                return dict(response.json())
        except httpx.TimeoutException as error:
            raise ProviderFailure("request_timeout", retriable=True) from error
        except httpx.TransportError as error:
            raise ProviderFailure("connection_failed", retriable=True) from error
        except (ValueError, KeyError) as error:
            raise ProviderFailure("invalid_provider_response", retriable=False) from error

    async def extract(self, pdf: bytes, model_id: str) -> dict[str, Any]:
        """Data-URL OCR preserves inputs and avoids a separate Files API upload."""
        body = {
            "model": model_id,
            "document": {
                "type": "document_url",
                "document_url": "data:application/pdf;base64,"
                + base64.b64encode(pdf).decode("ascii"),
            },
            "include_blocks": True,
            "include_image_base64": True,
            "table_format": "markdown",
        }
        return await self._post("/ocr", body, {"Authorization": f"Bearer {self.api_key}"})
