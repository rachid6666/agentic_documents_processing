from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/dev/synthetic-contract-v1"


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("network access is disabled for foundation tests")

    # HTTP transports are the external boundary. Windows asyncio uses loopback
    # sockets internally to implement its event-loop wakeup mechanism.
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", denied)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", denied)


@pytest.fixture
def raw_payload() -> dict[str, Any]:
    return json.loads((FIXTURE / "raw.mapping.json").read_text(encoding="utf-8"))


@pytest.fixture
def corrected_payload() -> dict[str, Any]:
    return json.loads((FIXTURE / "expected.mapping.json").read_text(encoding="utf-8"))


@pytest.fixture
def proposal_payload() -> dict[str, Any]:
    return json.loads((FIXTURE / "expected.operations.json").read_text(encoding="utf-8"))
