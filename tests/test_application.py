from __future__ import annotations

import asyncio
import base64
import io
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from agentic_doc_correction.adapters import HTTPModelProvider, ProviderFailure
from agentic_doc_correction.api import create_app
from agentic_doc_correction.config import load_model_catalog
from agentic_doc_correction.contracts import (
    CorrectionProposal,
    DocumentSnapshot,
    MappingPrecision,
    PricingSnapshot,
    ProcessingSnapshot,
)
from agentic_doc_correction.correction import (
    EditIntent,
    apply_proposal,
    make_operation,
    render_markdown,
)
from agentic_doc_correction.gateway import BudgetExceeded, ModelGateway
from agentic_doc_correction.persistence import CallRow, identifier, now
from agentic_doc_correction.pipeline import CorrectionWorkflow, revision_findings
from agentic_doc_correction.providers import MessageRole, ModelRequest, ProviderMessage
from agentic_doc_correction.service import perform_extraction
from agentic_doc_correction.settings import Settings
from agentic_doc_correction.storage import unpack_assets

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/dev/synthetic-contract-v1"


@pytest.fixture
def application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Any]]:
    settings = Settings(
        extraction_backend="mistral",
        database_url="sqlite:///" + str(tmp_path / "app.db"),
        artifact_root=tmp_path / "artifacts",
        max_repair_attempts=1,
    )
    app = create_app(settings)
    monkeypatch.setattr(app.state.service, "dispatch", lambda job_id: None)
    monkeypatch.setenv("MODEL_PROFILE", "qwen_local")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    with TestClient(app) as client:
        yield client, app.state.service
    app.state.service.executor.shutdown(wait=True)


def test_import_align_review_and_export(application: Any) -> None:
    client, service = application
    response = client.post(
        "/api/documents",
        data={"title": "Imported public sample", "classification": "public"},
        files={
            "pdf": ("contract.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf"),
            "markdown": ("raw.md", (FIXTURE / "raw.md").read_bytes(), "text/markdown"),
        },
    )
    assert response.status_code == 201, response.text
    document_id = response.json()["id"]
    structure = client.get(f"/api/documents/{document_id}/structure").json()
    assert structure["sections"]
    section = structure["sections"][0]
    result = client.get(
        f"/api/documents/{document_id}/sections/{section['section_id']}",
        params={"revision_id": structure["revision_id"]},
    )
    assert result.status_code == 200
    assert result.json()["blocks"][0]["source_fragments"][0]["alignment_method"] == "pdf_text"
    usage = client.get(f"/api/documents/{document_id}/usage").json()
    assert usage["calls"] == []
    exported = client.get(f"/api/documents/{document_id}/export")
    with ZipFile(io.BytesIO(exported.content)) as archive:
        assert {
            "document.md",
            "source-mapping.json",
            "correction-report.json",
            "cost-report.json",
        } <= set(archive.namelist())
        assert "thirty (30)" in archive.read("document.md").decode()
    assert (
        service.store.read(service.document(document_id).raw_markdown_key)
        == (FIXTURE / "raw.md").read_bytes()
    )


def test_fixture_navigation_performs_no_model_calls(application: Any) -> None:
    client, _service = application
    document_id = "doc_synthetic_msa_v1"
    structure = client.get(f"/api/documents/{document_id}/structure").json()
    revision = structure["revision_id"]
    for section in structure["sections"]:
        assert (
            client.get(
                f"/api/documents/{document_id}/sections/{section['section_id']}",
                params={"revision_id": revision},
            ).status_code
            == 200
        )
    source = client.get(
        f"/api/documents/{document_id}/blocks/blk_s2_notice_p1/sources",
        params={"revision_id": revision},
    ).json()
    assert [fragment["page_index"] for fragment in source["fragments"]] == [0, 1]
    assert client.get(f"/api/documents/{document_id}/usage").json()["calls"] == []
    assert client.get(f"/api/documents/{document_id}/pdf").content.startswith(b"%PDF")


def test_pdf_preview_preserves_original_bytes_and_ranges(application: Any) -> None:
    client, service = application
    document_id = "doc_synthetic_msa_v1"
    original = service.store.read(service.document(document_id).original_pdf_key)
    endpoint = f"/api/documents/{document_id}/pdf"
    response = client.get(endpoint)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == original

    preview = client.get(endpoint + "-preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "application/json"
    assert preview.headers["cache-control"] == "no-store"
    assert preview.headers["x-content-type-options"] == "nosniff"
    assert base64.b64decode(preview.json()["data"], validate=True) == original

    partial = client.get(endpoint, headers={"Range": "bytes=0-7"})
    assert partial.status_code == 206
    assert partial.content == original[:8]
    assert partial.headers["content-range"] == f"bytes 0-7/{len(original)}"


def test_deterministic_run_is_persisted_and_idempotent(application: Any) -> None:
    client, service = application
    body = {"profile_id": "qwen_local", "mode": "deterministic", "idempotency_key": "repeat-submit"}
    first = client.post("/api/documents/doc_synthetic_msa_v1/runs", json=body).json()
    second = client.post("/api/documents/doc_synthetic_msa_v1/runs", json=body).json()
    assert first["id"] == second["id"]
    workflow = CorrectionWorkflow(service.database, service.settings)
    workflow.execute(first["id"])
    completed = service.database.job(first["id"])
    assert completed.status in {"completed", "review_required"}, completed.error
    result = service.database.revision(completed.result_revision_id)
    paragraph = next(block for block in result.blocks if block.block_id == "blk_s2_notice_p1")
    assert [fragment.page_index for fragment in paragraph.source_fragments] == [0, 1]
    assert "thirty (30)" in paragraph.markdown
    assert result.model_call_ids == []
    assert render_markdown(result.blocks) == (FIXTURE / "expected.md").read_text(encoding="utf-8")
    workflow.execute(first["id"])
    assert service.database.job(first["id"]).result_revision_id == completed.result_revision_id


def test_shared_gateway_and_graph_with_mocked_ollama_protocol(application: Any) -> None:
    client, service = application
    requests = []

    def reply(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        assert payload["stream"] is False and payload["think"] is False
        assert payload["options"]["num_ctx"] == 8192
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"edits":[],"unresolved_issues":[]}'},
                "done": True,
                "prompt_eval_count": 100,
                "eval_count": 20,
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(reply))

    gateway = ModelGateway(service.database, service.settings, factory)
    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={"mode": "model"}).json()
    CorrectionWorkflow(service.database, service.settings, gateway).execute(run["id"])
    job = service.database.job(run["id"])
    assert job.status in {"completed", "review_required"}, job.error
    assert requests
    with service.database.sessions() as session:
        records = list(session.scalars(select(CallRow).where(CallRow.job_id == job.id)))
    assert records and all(record.payload["cost"]["total_cost"] == "0E-8" for record in records)
    assert all(record.payload["status"] == "success" for record in records)
    assert service.database.revision(job.result_revision_id).model_call_ids


def test_cancellation_stops_at_safe_boundary(application: Any) -> None:
    client, service = application
    run = client.post(
        "/api/documents/doc_synthetic_msa_v1/runs", json={"mode": "deterministic"}
    ).json()
    client.post(f"/api/runs/{run['id']}/cancel")
    CorrectionWorkflow(service.database, service.settings).execute(run["id"])
    assert service.database.job(run["id"]).status == "cancelled"


def test_atomic_document_reservations_prevent_overspend(application: Any) -> None:
    client, service = application
    run_ids = [
        client.post("/api/documents/doc_synthetic_msa_v1/runs", json={"mode": "model"}).json()["id"]
        for _ in range(2)
    ]
    gateway = ModelGateway(service.database, service.settings)
    profile = load_model_catalog(service.settings.model_catalog_path).get("qwen_local")
    from decimal import Decimal

    def reserve(job_id: str) -> bool:
        try:
            gateway._reserve(job_id, profile, Decimal("3"))
            return True
        except BudgetExceeded:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(reserve, run_ids)) == [False, True]


def test_authorization_and_document_ownership(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            database_url="sqlite:///" + str(tmp_path / "auth.db"),
            artifact_root=tmp_path / "objects",
            access_token="test-access",
        )
    )
    with TestClient(app) as client:
        assert client.get("/api/documents").status_code == 401
        preview = "/api/documents/doc_synthetic_msa_v1/pdf-preview"
        assert client.get(preview).status_code == 401
        assert (
            client.get(preview, headers={"Authorization": "Bearer test-access"}).status_code == 200
        )
        assert (
            client.get(
                "/api/documents", headers={"Authorization": "Bearer test-access"}
            ).status_code
            == 200
        )


def test_asset_zip_traversal_is_rejected() -> None:
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("../../image.png", b"untrusted")
    with pytest.raises(ValueError, match="relative path"):
        unpack_assets(buffer.getvalue(), max_bytes=1000, max_count=2)


def call_context(service: Any, run_id: str) -> tuple[ModelRequest, ProcessingSnapshot]:
    job = service.database.job(run_id)
    revision = service.database.revision(job.base_revision_id)
    profile = load_model_catalog(service.settings.model_catalog_path).get(job.profile_id)
    processing = revision.processing.model_copy(
        update={
            "provider": profile.provider,
            "model_id": profile.model_id,
            "model_profile_id": profile.profile_id,
            "data_residency": profile.data_residency.value,
        }
    )
    return ModelRequest(
        call_id=identifier("request"),
        workflow_run_id=run_id,
        node_id="correct_window",
        document_id=revision.document_id,
        input_revision_id=revision.revision_id,
        model_profile_id=job.profile_id,
        messages=[
            ProviderMessage(role=MessageRole.SYSTEM, content="Return JSON."),
            ProviderMessage(role=MessageRole.USER, content='{"blocks":[]}'),
        ],
        max_input_tokens=6000,
        max_output_tokens=2000,
    ), processing


@pytest.mark.parametrize("profile_id", ["openai", "deepseek_public", "mistral_eu"])
def test_hosted_adapters_use_documented_protocol(application: Any, profile_id: str) -> None:
    client, service = application
    run = client.post(
        "/api/documents/doc_synthetic_msa_v1/runs", json={"profile_id": profile_id}
    ).json()
    request, _ = call_context(service, run["id"])
    profile = load_model_catalog(service.settings.model_catalog_path).get(profile_id)

    def respond(incoming: httpx.Request) -> httpx.Response:
        body = json.loads(incoming.content)
        assert incoming.url.path.endswith("/chat/completions")
        assert incoming.headers["authorization"] == "Bearer fake-test-key"
        assert body["response_format"] == {"type": "json_object"}
        if profile_id == "openai":
            assert body["max_completion_tokens"] == 2000
            assert "max_tokens" not in body and "temperature" not in body
            assert body["reasoning_effort"] == "none"
            assert body["store"] is False and body["service_tier"] == "default"
        else:
            assert body["max_tokens"] == 2000
        if profile_id == "deepseek_public":
            assert body["thinking"] == {"type": "disabled"}
        return httpx.Response(
            200,
            json={
                "id": "provider-request-1",
                "choices": [{"message": {"content": '{"edits":[]}'}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "prompt_tokens_details": {"cached_tokens": 25},
                },
            },
        )

    adapter = HTTPModelProvider(
        profile, "https://provider.example/v1", "fake-test-key", httpx.MockTransport(respond)
    )
    response = asyncio.run(adapter.complete(request))
    assert response.usage.uncached_input_tokens == 75
    assert response.usage.cached_input_tokens == 25
    assert response.provider_request_id == "provider-request-1"


def test_openai_default_run_uses_gateway_and_accounts_for_usage(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    service.settings.currency = "USD"
    monkeypatch.delenv("MODEL_PROFILE")
    monkeypatch.setenv("OPENAI_API_KEY", "fake-test-key")
    monkeypatch.setenv("OPENAI_API_BASE_URL", "https://api.openai.com/v1")
    config = client.get("/api/config").json()
    assert config["default_profile"] == "openai"
    assert {profile["provider"] for profile in config["profiles"]} == {
        "openai",
        "ollama",
        "deepseek",
    }
    requests = []

    def reply(incoming: httpx.Request) -> httpx.Response:
        body = json.loads(incoming.content)
        requests.append(body)
        assert incoming.url == "https://api.openai.com/v1/chat/completions"
        assert incoming.headers["authorization"] == "Bearer fake-test-key"
        assert body["model"] == "gpt-5.4-mini"
        assert body["reasoning_effort"] == "none"
        return httpx.Response(
            200,
            json={
                "id": "openai-test-request",
                "choices": [{"message": {"content": '{"edits":[]}'}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 100,
                    "prompt_tokens_details": {"cached_tokens": 25},
                    "completion_tokens": 20,
                    "completion_tokens_details": {"reasoning_tokens": 4},
                },
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(reply))

    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
    assert run["profile_id"] == "openai" and run["currency"] == "USD"
    gateway = ModelGateway(service.database, service.settings, factory)
    CorrectionWorkflow(service.database, service.settings, gateway).execute(run["id"])
    job = service.database.job(run["id"])
    assert job.status in {"completed", "review_required"}, job.error
    assert requests
    records = service.usage(job.document_id)["calls"]
    for record in records:
        assert record["provider"] == "openai"
        assert record["usage"]["cached_input_tokens"] == 25
        assert record["usage"]["uncached_input_tokens"] == 75
        assert record["usage"]["reasoning_accounting"] == "included_in_output"
        assert record["cost"]["currency"] == "USD"
        assert record["cost"]["total_cost"] == "0.00014813"
        assert record["metadata"]["temperature_applied"] == "provider_default"
        assert record["metadata"]["reasoning_effort"] == "none"


def test_missing_openai_key_fails_before_dispatch(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    monkeypatch.setenv("OPENAI_API_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    run = client.post(
        "/api/documents/doc_synthetic_msa_v1/runs", json={"profile_id": "openai"}
    ).json()
    CorrectionWorkflow(service.database, service.settings).execute(run["id"])
    job = service.database.job(run["id"])
    assert job.status == "failed" and job.error is not None
    assert "OPENAI_API_KEY" in job.error
    assert job.call_count == 0
    assert not service.usage(job.document_id)["calls"]


@pytest.mark.parametrize(
    ("finish_reason", "message", "code"),
    [
        ("length", {"content": "{"}, "output_limit"),
        ("stop", {"content": None, "refusal": "Declined."}, "model_refusal"),
        ("content_filter", {"content": None}, "model_refusal"),
    ],
)
def test_openai_incomplete_and_refused_outputs_preserve_usage(
    application: Any, finish_reason: str, message: dict[str, Any], code: str
) -> None:
    client, service = application
    run = client.post(
        "/api/documents/doc_synthetic_msa_v1/runs", json={"profile_id": "openai"}
    ).json()
    request, _ = call_context(service, run["id"])
    profile = load_model_catalog(service.settings.model_catalog_path).get("openai")
    usage = {"prompt_tokens": 100, "completion_tokens": 20}

    def reply(incoming: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": message, "finish_reason": finish_reason}],
                "usage": usage,
            },
        )

    adapter = HTTPModelProvider(
        profile, "https://api.openai.com/v1", "fake-test-key", httpx.MockTransport(reply)
    )
    with pytest.raises(ProviderFailure, match=code) as result:
        asyncio.run(adapter.complete(request))
    assert result.value.usage == usage and result.value.retriable is False


@pytest.mark.parametrize(("spent", "reserved"), [("0", "0"), ("1", "0"), ("0", "1")])
def test_currency_change_preserves_document_budget(
    application: Any, spent: str, reserved: str
) -> None:
    _, service = application
    previous = service.start_run(
        "doc_synthetic_msa_v1", "qwen_local", "model", "previous-currency", dispatch=False
    )
    service.database.update_job(previous.id, spent_amount=spent, reserved_amount=reserved)
    service.settings.currency = "USD"
    current = service.start_run(
        previous.document_id, "openai", "model", "current-currency", dispatch=False
    )
    profile = load_model_catalog(service.settings.model_catalog_path).get("openai")
    gateway = ModelGateway(service.database, service.settings)
    if spent == reserved == "0":
        gateway._reserve(current.id, profile, Decimal("0.01"))
        assert service.database.job(current.id).call_count == 1
    else:
        with pytest.raises(BudgetExceeded, match="another currency"):
            gateway._reserve(current.id, profile, Decimal("0.01"))
        unchanged = service.database.job(current.id)
        assert unchanged.call_count == 0 and unchanged.reserved_amount == "0"


def test_retry_and_cache_each_have_a_ledger_record(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    attempts = []

    def respond(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"edits":[]}'},
                "prompt_eval_count": 100,
                "eval_count": 20,
                "done": True,
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(respond))

    monkeypatch.setattr("agentic_doc_correction.gateway.time.sleep", lambda seconds: None)
    gateway = ModelGateway(service.database, service.settings, factory)
    profile = load_model_catalog(service.settings.model_catalog_path).get("qwen_local")
    for _ in range(2):
        run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
        request, processing = call_context(service, run["id"])
        assert gateway.complete(request, profile, processing).ledger_call_id
    usage = service.usage("doc_synthetic_msa_v1")
    assert len(attempts) == 2
    assert len(usage["calls"]) == 3
    assert [call["status"] for call in usage["calls"]] == ["failed", "success", "success"]
    hit = usage["calls"][-1]
    assert hit["cache"]["source_call_id"] == usage["calls"][1]["call_id"]
    assert hit["usage_basis"] == "application_cache_reuse"
    assert hit["cost"]["known"] and float(hit["cost"]["total_cost"]) == 0
    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
    request, processing = call_context(service, run["id"])
    request.temperature = 0.5
    gateway.complete(request, profile, processing)
    assert len(attempts) == 3


def test_worker_resume_reuses_completed_call_after_checkpoint_failure(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"edits":[]}'},
                "prompt_eval_count": 100,
                "eval_count": 20,
                "done": True,
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(respond))

    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
    gateway = ModelGateway(service.database, service.settings, factory)
    workflow = CorrectionWorkflow(service.database, service.settings, gateway)
    checkpoint = workflow._checkpoint

    def interrupted(state: Any, **updates: Any) -> dict[str, Any]:
        if updates.get("call_id"):
            raise RuntimeError("simulated worker interruption after persisted response")
        return checkpoint(state, **updates)

    monkeypatch.setattr(workflow, "_checkpoint", interrupted)
    workflow.execute(run["id"])
    assert service.database.job(run["id"]).status == "failed"
    service.database.update_job(run["id"], status="queued")
    CorrectionWorkflow(service.database, service.settings, gateway).execute(run["id"])
    assert service.database.job(run["id"]).status in {"completed", "review_required"}
    assert any(
        call["usage_basis"] == "application_cache_reuse"
        for call in service.usage("doc_synthetic_msa_v1")["calls"]
    )
    assert len(calls) == 2  # Two distinct windows, with no repeated provider request.


def test_tools_supply_pdf_evidence_without_consuming_a_repair(application: Any) -> None:
    client, service = application
    service.settings.max_repair_attempts = 0
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        context = json.loads(body["messages"][-1]["content"])
        calls.append(context)
        if len(calls) == 1:
            reply = {"evidence_requests": [{"tool": "read_page", "page_index": 0}]}
        else:
            reply = {"edits": []}
        return httpx.Response(
            200,
            json={
                "message": {"content": json.dumps(reply)},
                "prompt_eval_count": 100,
                "eval_count": 20,
                "done": True,
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(respond))

    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
    gateway = ModelGateway(service.database, service.settings, factory)
    CorrectionWorkflow(service.database, service.settings, gateway).execute(run["id"])
    assert service.database.job(run["id"]).status in {"completed", "review_required"}
    assert "Infrastructure" in calls[1]["tool_results"][0]["pdf_text"]
    assert all(
        call["repair_attempt_index"] == 0 for call in service.usage("doc_synthetic_msa_v1")["calls"]
    )


def test_import_preserves_original_bytes_and_headingless_content(application: Any) -> None:
    client, service = application
    markdown = b"\xef\xbb\xbfA standalone paragraph with EUR 1,500.00.\r\n"
    metadata = b'{\n  "external_format": "unknown"\n}\n'
    response = client.post(
        "/api/documents",
        data={"title": "Headingless source"},
        files={
            "pdf": ("original.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf"),
            "markdown": ("raw.md", markdown, "text/markdown"),
            "metadata": ("metadata.json", metadata, "application/json"),
        },
    )
    assert response.status_code == 201, response.text
    document = service.document(response.json()["id"])
    assert service.store.read(document.raw_markdown_key) == markdown
    assert service.store.read(document.metadata_key) == metadata
    structure = client.get(f"/api/documents/{document.id}/structure").json()
    assert structure["sections"] == []
    section = client.get(
        f"/api/documents/{document.id}/sections/document",
        params={"revision_id": structure["revision_id"]},
    ).json()
    assert section["section"] is None
    assert section["blocks"][0]["mapping_precision"] == "unresolved"


def test_duplicate_parallel_submissions_resolve_to_one_job(application: Any) -> None:
    _, service = application

    def submit(_: int) -> str:
        return service.start_run(
            "doc_synthetic_msa_v1", "qwen_local", "model", "same-key", dispatch=False
        ).id

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert len(set(pool.map(submit, range(3)))) == 1


def test_operation_identity_is_scoped_to_its_revision(raw_payload: dict[str, Any]) -> None:
    revision = DocumentSnapshot.model_validate(raw_payload).revision
    block = next(block for block in revision.blocks if block.heading_level == 4)
    intent = EditIntent(
        operation_id="model_op_1",
        edit_type="set_heading_level",
        target_block_ids=[block.block_id],
        arguments={"level": 3},
        evidence_fragment_ids=[block.source_fragments[0].fragment_id],
        reason="Source clause hierarchy.",
    )
    operation = make_operation(intent, revision, 0, {block.block_id})
    assert operation.operation_id != intent.operation_id
    assert operation.proposed_operation_id == intent.operation_id
    proposal = CorrectionProposal(
        proposal_id="proposal_test",
        document_id=revision.document_id,
        base_revision_id=revision.revision_id,
        prompt_id="test",
        prompt_version="1",
        prompt_sha256="0" * 64,
        operations=[operation],
        created_at=now(),
    )
    corrected = apply_proposal(revision, proposal, "rev_identity_test")
    assert apply_proposal(corrected, proposal, "rev_repeated") is corrected
    changed = intent.model_copy(update={"arguments": {"level": 2}})
    assert (
        make_operation(changed, corrected, 0, {block.block_id}).operation_id
        != operation.operation_id
    )


def test_failed_remote_request_keeps_unknown_billing_reservation(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decimal import Decimal

    client, service = application
    run = client.post(
        "/api/documents/doc_synthetic_msa_v1/runs", json={"profile_id": "deepseek_public"}
    ).json()
    request, processing = call_context(service, run["id"])
    profile = (
        load_model_catalog(service.settings.model_catalog_path)
        .get("deepseek_public")
        .model_copy(update={"max_retries": 0})
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("DEEPSEEK_API_BASE_URL", "https://api.deepseek.com/v1")

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(fail))

    gateway = ModelGateway(service.database, service.settings, factory)
    price = PricingSnapshot(
        pricing_catalog_version="test-v1",
        provider=profile.provider,
        model_id=profile.model_id,
        status="known",
        currency="EUR",
        effective_date="2026-11-29",
        source="Synthetic test rates",
        input_per_million="1",
        output_per_million="1",
    )
    monkeypatch.setattr(gateway, "pricing", lambda selected: price)
    from agentic_doc_correction.adapters import ProviderFailure

    with pytest.raises(ProviderFailure, match="request_timeout"):
        gateway.complete(request, profile, processing)
    records = service.usage("doc_synthetic_msa_v1")["calls"]
    assert len(records) == 1 and records[0]["status"] == "failed"
    assert records[0]["billing_status"] == "unknown" and not records[0]["cost"]["known"]
    assert Decimal(service.database.job(run["id"]).reserved_amount) > 0


def test_ocr_protocol_page_billing_and_cache(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    calls = []
    profile = (
        load_model_catalog(service.settings.model_catalog_path)
        .get("mistral_eu")
        .model_copy(update={"model_id": "mistral-ocr-latest"})
    )
    monkeypatch.setenv("MISTRAL_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("MISTRAL_API_BASE_URL", "https://api.eu.mistral.ai/v1")

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        assert request.url.path == "/v1/ocr"
        assert body["document"]["document_url"].startswith("data:application/pdf;base64,")
        assert body["include_blocks"] and body["include_image_base64"]
        return httpx.Response(
            200,
            json={
                "pages": [{"index": 0, "markdown": "# Contract"}],
                "usage_info": {"pages_processed": 2},
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(respond))

    gateway = ModelGateway(service.database, service.settings, factory)
    price = PricingSnapshot(
        pricing_catalog_version="test-v1",
        provider=profile.provider,
        model_id=profile.model_id,
        status="known",
        currency="EUR",
        effective_date="2026-11-29",
        source="Synthetic test rates",
        input_per_million="0",
        output_per_million="0",
        per_page="0.01",
    )
    monkeypatch.setattr(gateway, "pricing", lambda selected: price)
    for _ in range(2):
        run = client.post("/api/documents/doc_synthetic_msa_v1/extract", json={}).json()
        request, processing = call_context(service, run["id"])
        processing = processing.model_copy(update={"model_id": profile.model_id})
        assert gateway.extract(request, profile, processing, b"%PDF-test", 2)["pages"]
    records = service.usage("doc_synthetic_msa_v1")["calls"]
    assert len(calls) == 1 and len(records) == 2
    assert records[0]["stage"] == "extraction"
    assert records[0]["cost"]["total_cost"] == "0.02"
    assert records[1]["usage_basis"] == "application_cache_reuse"


def test_join_retains_mixed_precision_sources(raw_payload: dict[str, Any]) -> None:
    revision = DocumentSnapshot.model_validate(raw_payload).revision
    first = next(block for block in revision.blocks if block.block_id == "blk_s2_notice_p1")
    second = next(block for block in revision.blocks if block.block_id == "blk_s2_notice_p2")
    second.mapping_precision = MappingPrecision.APPROXIMATE
    second.source_fragments[0].mapping_precision = MappingPrecision.APPROXIMATE
    intent = EditIntent(
        operation_id="op_cross_page",
        edit_type="merge_blocks",
        target_block_ids=[first.block_id, second.block_id],
        reason="Reviewed cross-page sentence.",
        evidence_fragment_ids=[
            fragment.fragment_id for block in (first, second) for fragment in block.source_fragments
        ],
    )
    operation = make_operation(intent, revision, 0, {first.block_id, second.block_id})
    proposal = CorrectionProposal(
        proposal_id="proposal_mixed",
        document_id=revision.document_id,
        base_revision_id=revision.revision_id,
        prompt_id="test",
        prompt_version="1",
        prompt_sha256="0" * 64,
        operations=[operation],
        created_at=now(),
    )
    corrected = apply_proposal(revision, proposal, "rev_join_mixed")
    joined = next(block for block in corrected.blocks if block.block_id == first.block_id)
    assert joined.mapping_precision.value == "approximate"
    assert [fragment.page_index for fragment in joined.source_fragments] == [0, 1]
    assert joined.original_markdown == first.markdown + "\n\n" + second.markdown


def test_execution_deadline_records_interrupted_local_call(application: Any) -> None:
    import time

    client, service = application
    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
    request, processing = call_context(service, run["id"])
    request.metadata["deadline_monotonic"] = time.monotonic() + 0.5
    profile = load_model_catalog(service.settings.model_catalog_path).get("qwen_local")

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2)
        return httpx.Response(200, json={})

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(slow))

    gateway = ModelGateway(service.database, service.settings, factory)
    with pytest.raises(BudgetExceeded, match="execution-time"):
        gateway.complete(request, profile, processing)
    call = service.usage("doc_synthetic_msa_v1")["calls"][0]
    assert call["status"] == "failed"
    assert call["error"]["code"] == "execution_time_limit"
    assert call["cost"]["known"] and float(call["cost"]["total_cost"]) == 0


def test_invalid_model_reply_stops_at_call_cap_with_review_findings(application: Any) -> None:
    client, service = application
    service.settings.max_calls_per_run = 1

    def invalid(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {"content": "invalid JSON"},
                "prompt_eval_count": 100,
                "eval_count": 20,
                "done": True,
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(invalid))

    run = client.post("/api/documents/doc_synthetic_msa_v1/runs", json={}).json()
    gateway = ModelGateway(service.database, service.settings, factory)
    CorrectionWorkflow(service.database, service.settings, gateway).execute(run["id"])
    job = service.database.job(run["id"])
    assert job.status == "review_required" and job.call_count == 1
    revision = service.database.revision(job.result_revision_id)
    assert any(finding.code == "AGENT_REVIEW_REQUIRED" for finding in revision.validation_findings)
    assert revision.processing.parameters["model_called"] is True


def test_late_document_window_keeps_its_relevant_outline(application: Any) -> None:
    _, service = application
    document = service.import_document(
        (FIXTURE / "source.pdf").read_bytes(),
        "\n\n".join(f"# {index}. Chapter {index}" for index in range(1, 41)),
        title="Long outline context",
        classification="public",
    )
    run = service.start_run(document.id, "qwen_local", "model", "late-window", dispatch=False)
    revision = service.database.revision(run.base_revision_id)
    last = revision.blocks[-1]
    contexts = []

    def respond(request: httpx.Request) -> httpx.Response:
        contexts.append(json.loads(json.loads(request.content)["messages"][-1]["content"]))
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"edits":[]}'},
                "prompt_eval_count": 100,
                "eval_count": 20,
                "done": True,
            },
        )

    def factory(profile: Any, endpoint: str, key: str) -> HTTPModelProvider:
        return HTTPModelProvider(profile, endpoint, key, httpx.MockTransport(respond))

    gateway = ModelGateway(service.database, service.settings, factory)
    CorrectionWorkflow(service.database, service.settings, gateway).plan(
        {
            "run_id": run.id,
            "revision_id": revision.revision_id,
            "active_ids": [last.block_id],
        }
    )
    assert contexts[0]["outline"][0]["heading_block_id"] == last.block_id
    assert contexts[0]["outline"][0]["extracted_level"] == 1
    assert contexts[0]["outline"][0]["proposed_level"] == 2
    assert contexts[0]["allowed_target_block_ids"] == [last.block_id]
    assert len(contexts[0]["outline"]) <= 12


def test_local_model_alias_retains_zero_api_spend(application: Any) -> None:
    _, service = application
    profile = load_model_catalog(service.settings.model_catalog_path).get("qwen_local")
    profile = profile.model_copy(update={"model_id": "local-qwen-alias"})
    service.settings.currency = "USD"
    price = ModelGateway(service.database, service.settings).pricing(profile)
    assert price.model_id == "local-qwen-alias"
    assert price.status.value == "local_zero_api_spend"
    assert price.currency == "USD" and price.hardware_cost_treatment.value == "excluded"


def test_heading_repairs_receive_agent_argument_names(raw_payload: dict[str, Any]) -> None:
    revision = DocumentSnapshot.model_validate(raw_payload).revision
    block = next(block for block in revision.blocks if block.heading_level is not None)
    intent = EditIntent(
        operation_id="op_argument_test",
        edit_type="set_heading_level",
        target_block_ids=[block.block_id],
        arguments={"new_level": 2},
        evidence_fragment_ids=[block.source_fragments[0].fragment_id],
        reason="Source heading hierarchy.",
    )
    with pytest.raises(ValueError, match=r"arguments\.level"):
        make_operation(intent, revision, 0, {block.block_id})
    unchanged = intent.model_copy(update={"arguments": {"level": block.heading_level}})
    with pytest.raises(ValueError, match="Omit this operation"):
        make_operation(unchanged, revision, 0, {block.block_id})


def test_unfixed_furniture_and_cross_page_splits_remain_visible(
    raw_payload: dict[str, Any],
) -> None:
    revision = DocumentSnapshot.model_validate(raw_payload).revision
    findings = revision_findings(revision)
    codes = {finding.code for finding in findings}
    assert {"PAGE_FURNITURE_REMAINS", "POSSIBLE_CROSS_PAGE_SPLIT", "IMAGE_UNRESOLVED"} <= codes
    split = next(finding for finding in findings if finding.code == "POSSIBLE_CROSS_PAGE_SPLIT")
    assert split.evidence[0].block_ids == ["blk_s2_notice_p1", "blk_s2_notice_p2"]


def test_pdf_only_upload_queues_extraction_and_creates_markdown(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    monkeypatch.setenv("MISTRAL_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("MISTRAL_EXTRACTION_API_BASE_URL", "https://api.eu.mistral.ai/v1")
    monkeypatch.setenv("MISTRAL_EXTRACTION_MODEL_ID", "mistral-ocr-latest")
    price = PricingSnapshot(
        pricing_catalog_version="test-v1",
        provider="mistral",
        model_id="mistral-ocr-latest",
        status="known",
        currency="EUR",
        effective_date="2026-11-29",
        source="Synthetic test rates",
        input_per_million="0",
        output_per_million="0",
        per_page="0.01",
    )
    monkeypatch.setattr(ModelGateway, "pricing", lambda self, profile: price)
    config = client.get("/api/config")
    assert config.json()["extraction_setup"] == {"ready": True, "issues": []}
    assert "test-only-placeholder" not in config.text
    requests = []

    async def extract(
        self: Any, path: str, body: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        requests.append(body)
        assert path == "/ocr" and body["include_blocks"]
        return {
            "pages": [{"index": 0, "markdown": "# MASTER SERVICES AGREEMENT\n\nExtracted clause."}],
            "usage_info": {"pages_processed": 2},
        }

    monkeypatch.setattr(HTTPModelProvider, "_post", extract)
    pdf = (FIXTURE / "source.pdf").read_bytes()

    def upload() -> dict[str, Any]:
        response = client.post(
            "/api/documents",
            data={"title": "PDF-only workflow", "extract_markdown": "true"},
            files={"pdf": ("source.pdf", pdf, "application/pdf")},
        )
        assert response.status_code == 201, response.text
        return response.json()

    first = upload()
    repeated = upload()
    job_id = first["extraction_run"]["id"]
    assert repeated["extraction_run"]["id"] == job_id
    assert first["extraction_run"]["mode"] == "extraction"
    document = service.document(first["id"])
    original_markdown_key = document.raw_markdown_key
    assert service.store.read(original_markdown_key) == b""
    assert client.get(f"/api/documents/{document.id}/export").status_code == 409
    perform_extraction(service.database, service.settings, job_id)
    completed = service.database.job(job_id)
    assert completed.status == "completed", completed.error
    revision = service.database.revision(completed.result_revision_id)
    assert revision.blocks[0].markdown == "# MASTER SERVICES AGREEMENT"
    assert "Extracted clause." in service.store.read(revision.artifact_uri).decode()
    assert service.store.read(service.document(document.id).original_pdf_key) == pdf
    assert service.store.read(original_markdown_key) == b""
    assert len(requests) == 1
    assert upload()["extraction_run"] is None
    usage = client.get(f"/api/documents/{document.id}/usage").json()
    assert usage["calls"][0]["stage"] == "extraction"
    assert usage["by_stage"]["extraction"]["EUR"] == "0.02"
    assert client.get(f"/api/documents/{document.id}/export").status_code == 200


def test_missing_extraction_setup_is_actionable_and_can_be_resumed(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    monkeypatch.setenv("MISTRAL_API_KEY", "")
    monkeypatch.setenv("MISTRAL_EXTRACTION_API_BASE_URL", "")
    monkeypatch.setenv("MISTRAL_EXTRACTION_MODEL_ID", "mistral-ocr-latest")
    config = client.get("/api/config").json()["extraction_setup"]
    assert config["ready"] is False
    assert len(config["issues"]) == 3
    assert "MISTRAL_API_KEY" in config["issues"][0]
    assert "MISTRAL_EXTRACTION_API_BASE_URL" in config["issues"][1]
    assert "per_page" in config["issues"][2]
    pdf = (FIXTURE / "source.pdf").read_bytes()
    response = client.post(
        "/api/documents",
        data={"extract_markdown": "true", "title": "Missing extraction setup"},
        files={"pdf": ("source.pdf", pdf, "application/pdf")},
    ).json()
    job_id = response["extraction_run"]["id"]
    perform_extraction(service.database, service.settings, job_id)
    failed = client.get(f"/api/runs/{job_id}").json()
    assert failed["status"] == "failed"
    assert failed["error_kind"] == "configuration"
    assert failed["stage"] == "Mistral setup required"
    assert all(issue in failed["error"] for issue in config["issues"])
    assert failed["call_count"] == 0
    assert service.usage(response["id"])["calls"] == []
    assert service.store.read(service.document(response["id"]).original_pdf_key) == pdf
    resumed = client.post(f"/api/runs/{job_id}/resume").json()
    assert resumed["id"] == job_id
    assert resumed["status"] == "queued"


def test_extraction_setup_reports_invalid_endpoint_and_pricing(
    application: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, service = application
    monkeypatch.setenv("MISTRAL_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("MISTRAL_EXTRACTION_API_BASE_URL", "https://api.mistral.ai/v1")
    service.settings.pricing_path = tmp_path / "invalid-pricing.yaml"
    service.settings.pricing_path.write_text("entries: [", encoding="utf-8")
    setup = client.get("/api/config").json()["extraction_setup"]
    assert setup["ready"] is False
    assert len(setup["issues"]) == 2
    assert "allowlist" in setup["issues"][0]
    assert "PRICING_CONFIG_PATH" in setup["issues"][1]
    assert "test-only-placeholder" not in str(setup)


def test_existing_markdown_import_skips_automatic_extraction(application: Any) -> None:
    client, _ = application
    response = client.post(
        "/api/documents",
        data={"extract_markdown": "true"},
        files={
            "pdf": ("source.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf"),
            "markdown": ("raw.md", (FIXTURE / "raw.md").read_bytes(), "text/markdown"),
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["extraction_run"] is None


def test_local_extraction_upload_and_export(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    service.settings.extraction_backend = "docling"
    monkeypatch.setattr(
        "agentic_doc_correction.local_extraction.extract_pdf",
        lambda pdf: {
            "pages": [
                {
                    "markdown": (FIXTURE / "raw.md").read_text(),
                    "images": [
                        {
                            "id": "images/missing-annex-a.png",
                            "image_base64": base64.b64encode(
                                (FIXTURE / "assets/annex-a.png").read_bytes()
                            ).decode(),
                        }
                    ],
                }
            ],
            "docling_document": {"name": "fixture"},
        },
    )
    response = client.post(
        "/api/documents",
        data={"extract_markdown": "true", "title": "Local extraction"},
        files={"pdf": ("sample.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf")},
    )
    assert response.status_code == 201
    job_id = response.json()["extraction_run"]["id"]
    perform_extraction(service.database, service.settings, job_id)
    job = service.database.job(job_id)
    assert job.status == "completed", job.error
    revision = service.database.revision(job.result_revision_id)
    assert job.profile_id == "docling_local"
    assert revision.processing.data_residency == "local"
    assert revision.blocks
    assert revision.model_call_ids == []

    perform_extraction(service.database, service.settings, job_id)
    assert service.database.job(job_id).result_revision_id == revision.revision_id
    exported = client.get(f"/api/documents/{response.json()['id']}/export")
    assert exported.status_code == 200
    with ZipFile(io.BytesIO(exported.content)) as archive:
        assert "document.md" in archive.namelist()
        assert (
            archive.read("images/missing-annex-a.png")
            == (FIXTURE / "assets/annex-a.png").read_bytes()
        )


def test_local_extraction_configuration(application: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, service = application
    service.settings.extraction_backend = "docling"
    monkeypatch.setattr("agentic_doc_correction.local_extraction.setup_issues", lambda: [])
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    response = client.get("/api/config").json()
    assert response["extraction_model"] == "Docling (local)"
    assert response["extraction_setup"] == {"ready": True, "issues": []}


def test_resume_legacy_extraction_uses_local_backend(application: Any) -> None:
    client, service = application
    service.settings.extraction_backend = "docling"
    response = client.post(
        "/api/documents",
        data={"extract_markdown": "true"},
        files={"pdf": ("legacy.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf")},
    )
    job_id = response.json()["extraction_run"]["id"]
    service.database.update_job(
        job_id,
        profile_id="mistral_eu",
        status="failed",
        stage="Extracting with Mistral",
        error="Set MISTRAL_API_KEY on the backend to generate Markdown from the PDF.",
        error_kind="extraction",
    )
    resumed = client.post(f"/api/runs/{job_id}/resume").json()
    assert resumed["profile_id"] == "docling_local"
    assert resumed["status"] == "queued"
    assert resumed["stage"] == "queued"
    assert resumed["error"] is None
    assert resumed["error_kind"] is None


def test_import_preserves_identical_images_under_distinct_names(application: Any) -> None:
    client, service = application
    image = (FIXTURE / "assets/annex-a.png").read_bytes()
    names = ["images/first.png", "images/second.png"]
    markdown = (
        "# Repeated images\n\n![First](images/first.png)\n\n"
        "![Second](images/second.png)\n\n![Repeat](images/first.png)\n"
    )
    assets = io.BytesIO()
    with ZipFile(assets, "w") as archive:
        for name in names:
            archive.writestr(name, image)
    response = client.post(
        "/api/documents",
        files={
            "pdf": ("images.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf"),
            "markdown": ("raw.md", markdown.encode(), "text/markdown"),
            "assets": ("images.zip", assets.getvalue(), "application/zip"),
        },
    )
    assert response.status_code == 201, response.text
    document = service.document(response.json()["id"])
    revision = service.database.revision(document.current_revision_id)
    assert len(revision.assets) == 2
    assert len({asset.asset_id for asset in revision.assets}) == 2
    assert len({asset.sha256 for asset in revision.assets}) == 1
    assert len({asset["storage_key"] for asset in document.assets.values()}) == 1
    images = [block.image for block in revision.blocks if block.image is not None]
    assert len(images) == 3 and images[0] == images[2]
    assert all(image.resolved for image in images)
    exported = client.get(f"/api/documents/{document.id}/export")
    assert exported.status_code == 200
    with ZipFile(io.BytesIO(exported.content)) as archive:
        for name in names:
            assert archive.read(name) == image
            assert name in archive.read("document.md").decode()


def test_cached_local_extraction_recovers_repeated_images(
    application: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = application
    service.settings.extraction_backend = "docling"
    image = (FIXTURE / "assets/annex-a.png").read_bytes()
    markdown = (
        "# Repeated images\n\n![First](first.png)\n\n"
        "![Second](second.png)\n\n![Repeat](first.png)\n"
    )
    extraction = {
        "pages": [
            {
                "markdown": markdown,
                "images": [
                    {"id": name, "image_base64": base64.b64encode(image).decode()}
                    for name in ["first.png", "second.png", "first.png"]
                ],
            }
        ],
        "docling_document": {"name": "repeated-images"},
    }
    original_response = json.dumps(extraction).encode()
    response_key = service.store.put(original_response)
    uploaded = client.post(
        "/api/documents",
        data={"extract_markdown": "true"},
        files={"pdf": ("cached.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf")},
    )
    assert uploaded.status_code == 201
    job_id = uploaded.json()["extraction_run"]["id"]
    service.database.update_job(
        job_id,
        status="failed",
        error="asset IDs must be unique within a revision",
        error_kind="extraction",
        checkpoint={"docling_response_key": response_key},
    )
    monkeypatch.setattr(
        "agentic_doc_correction.local_extraction.extract_pdf",
        lambda pdf: pytest.fail("The saved extraction response must be reused."),
    )
    resumed = client.post(f"/api/runs/{job_id}/resume")
    assert resumed.status_code == 202
    perform_extraction(service.database, service.settings, job_id)
    job = service.database.job(job_id)
    assert job.status == "completed", job.error
    revision = service.database.revision(job.result_revision_id)
    assert len(revision.assets) == 2
    assert len({asset.asset_id for asset in revision.assets}) == 2
    assert len({asset.sha256 for asset in revision.assets}) == 1
    assert len([block for block in revision.blocks if block.image is not None]) == 3
    assert service.store.read(response_key) == original_response
    assert job.checkpoint["docling_response_key"] == response_key
    assert service.usage(job.document_id)["calls"] == []
    exported = client.get(f"/api/documents/{job.document_id}/export")
    assert exported.status_code == 200
    with ZipFile(io.BytesIO(exported.content)) as archive:
        assert archive.read("first.png") == archive.read("second.png") == image
    perform_extraction(service.database, service.settings, job_id)
    assert service.database.job(job_id).result_revision_id == revision.revision_id


def test_canonical_import_preserves_declared_asset_identity(application: Any) -> None:
    client, service = application
    metadata = json.loads((FIXTURE / "expected.mapping.json").read_text())
    declared_assets = metadata["revision"]["assets"]
    assert len(declared_assets) == 1
    image = (FIXTURE / "assets/annex-a.png").read_bytes()
    assets = io.BytesIO()
    with ZipFile(assets, "w") as archive:
        archive.writestr(declared_assets[0]["uri"], image)
    response = client.post(
        "/api/documents",
        files={
            "pdf": ("canonical.pdf", (FIXTURE / "source.pdf").read_bytes(), "application/pdf"),
            "markdown": ("raw.md", (FIXTURE / "expected.md").read_bytes(), "text/markdown"),
            "metadata": ("mapping.json", json.dumps(metadata).encode(), "application/json"),
            "assets": ("images.zip", assets.getvalue(), "application/zip"),
        },
    )
    assert response.status_code == 201, response.text
    document = service.document(response.json()["id"])
    revision = service.database.revision(document.current_revision_id)
    assert [asset.model_dump(mode="json") for asset in revision.assets] == declared_assets
    exported = client.get(f"/api/documents/{document.id}/export")
    with ZipFile(io.BytesIO(exported.content)) as archive:
        assert archive.read(declared_assets[0]["uri"]) == image
