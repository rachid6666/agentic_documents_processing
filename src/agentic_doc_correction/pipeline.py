"""Bounded LangGraph correction workflow with revision checkpoints and inspectable tools."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from typing import Any, Protocol, TypedDict, cast

import yaml
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from agentic_doc_correction.config import (
    DataClassification,
    ModelProfile,
    load_model_catalog,
    select_profile,
)
from agentic_doc_correction.contracts import (
    CorrectionProposal,
    DocumentBlock,
    DocumentRevision,
    EditStatus,
    EvidenceAnchor,
    ProcessingSnapshot,
    ValidationFinding,
)
from agentic_doc_correction.correction import (
    AgentReply,
    EvidenceRequest,
    apply_proposal,
    deterministic_intents,
    make_operation,
    proposed_heading_level,
)
from agentic_doc_correction.gateway import BudgetExceeded, ModelGateway
from agentic_doc_correction.ingestion import derive_sections, digest
from agentic_doc_correction.persistence import (
    AuditRow,
    Database,
    DocumentRow,
    JobRow,
    identifier,
    now,
)
from agentic_doc_correction.providers import MessageRole, ModelRequest, ProviderMessage
from agentic_doc_correction.settings import Settings


def token_estimate(value: Any) -> int:
    """Labeled byte-based fallback with headroom. No remote tokenizer calls."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return math.ceil(len(text.encode("utf-8")) / 2) + 32


def compact_block(block: DocumentBlock) -> dict[str, Any]:
    return {
        "id": block.block_id,
        "type": block.block_type.value,
        "markdown": block.markdown,
        "level": block.heading_level,
        "sources": [
            {
                "id": fragment.fragment_id,
                "page_index": fragment.page_index,
                "bbox": fragment.bbox.model_dump() if fragment.bbox else None,
            }
            for fragment in block.source_fragments
        ],
    }


def revision_findings(revision: DocumentRevision) -> list[ValidationFinding]:
    findings: list[ValidationFinding] = []
    last_level = 0
    for block in revision.blocks:
        code, category, message = "", "mapping", ""
        if block.mapping_precision.value == "unresolved":
            code, message = (
                "SOURCE_UNRESOLVED",
                block.unresolved_reason or "Source mapping is unresolved.",
            )
        if block.image is not None and not block.image.resolved:
            code, category, message = (
                "IMAGE_UNRESOLVED",
                "image",
                "The referenced image asset is unavailable.",
            )
        if block.heading_level:
            if block.heading_level > last_level + 1:
                code, category, message = (
                    "HEADING_LEVEL_GAP",
                    "structure",
                    "Heading hierarchy skips a level.",
                )
            last_level = block.heading_level
        if code:
            findings.append(
                ValidationFinding(
                    finding_id=identifier("finding"),
                    document_id=revision.document_id,
                    revision_id=revision.revision_id,
                    code=code,
                    category=category,
                    severity="warning",
                    status="open",
                    message=message,
                    evidence=[
                        EvidenceAnchor(
                            evidence_id=identifier("ev"),
                            block_ids=[block.block_id],
                            rationale=message,
                        )
                    ],
                    validator_version="application-v1",
                    created_at=now(),
                )
            )
    remaining_checks = {
        "remove_page_furniture": (
            "PAGE_FURNITURE_REMAINS",
            "structure",
            "Repeated marginal page content remains in the corrected blocks.",
        ),
        "merge_blocks": (
            "POSSIBLE_CROSS_PAGE_SPLIT",
            "content",
            "An unfinished paragraph may continue on the next page. Review its source fragments.",
        ),
    }
    for intent in deterministic_intents(revision, revision.blocks):
        if intent.edit_type not in remaining_checks:
            continue
        code, category, message = remaining_checks[intent.edit_type]
        findings.append(
            ValidationFinding(
                finding_id=identifier("finding"),
                document_id=revision.document_id,
                revision_id=revision.revision_id,
                code=code,
                category=category,
                severity="warning",
                status="open",
                message=message,
                evidence=[
                    EvidenceAnchor(
                        evidence_id=identifier("ev"),
                        block_ids=intent.target_block_ids,
                        source_fragment_ids=intent.evidence_fragment_ids,
                        rationale=message,
                    )
                ],
                validator_version="application-v1",
                created_at=now(),
            )
        )
    return findings


class GraphState(TypedDict, total=False):
    run_id: str
    revision_id: str
    block_ids: list[str]
    cursor: int
    active_ids: list[str]
    extra_ids: list[str]
    next_cursor: int
    repair_attempt: int
    tool_count: int
    reply: dict[str, Any]
    errors: list[str]
    issues: list[str]
    finished: bool
    processing: dict[str, Any]
    tool_results: list[dict[str, Any]]
    needs_context: bool
    phase: str
    image_keys: list[str]
    call_id: str


class GraphNode(Protocol):
    def __call__(self, state: GraphState) -> dict[str, Any]: ...


class CorrectionWorkflow:
    def __init__(
        self, database: Database, settings: Settings, gateway: ModelGateway | None = None
    ) -> None:
        self.db, self.settings = database, settings
        self.gateway = gateway or ModelGateway(database, settings)
        self.started = time.monotonic()
        self.prompt = settings.prompt_path.read_text(encoding="utf-8")
        parts = self.prompt.split("---", 2)
        header = yaml.safe_load(parts[1]) if len(parts) == 3 and not parts[0].strip() else None
        if not isinstance(header, dict) or header.get("output_contract") != "AgentReply":
            raise ValueError("The correction prompt must declare its AgentReply output contract.")
        self.prompt_id = str(header["prompt_id"])
        self.prompt_version = str(header["version"])

    def _profile(self, job: JobRow) -> ModelProfile:
        with self.db.sessions() as session:
            document = session.get(DocumentRow, job.document_id)
            if document is None:
                raise ValueError("document is unavailable")
            catalog = load_model_catalog(self.settings.model_catalog_path)
            return select_profile(
                catalog, job.profile_id, DataClassification(document.classification)
            )

    def _boundary(self, state: GraphState, stage: str) -> JobRow:
        job = self.db.job(state["run_id"])
        if job.cancel_requested:
            raise InterruptedError("Cancelled between processing boundaries.")
        if (
            stage != "Reconciling section boundaries and preparing export"
            and time.monotonic() - self.started > self.settings.max_run_seconds
        ):
            raise BudgetExceeded("The run reached its execution-time budget.")
        self.db.update_job(
            job.id,
            stage=stage,
            progress=min(
                95, int(90 * state.get("cursor", 0) / max(1, len(state.get("block_ids", []))))
            ),
        )
        return job

    def _checkpoint(self, state: GraphState, **updates: Any) -> dict[str, Any]:
        checkpoint = dict(state)
        checkpoint.update(updates)
        self.db.update_job(state["run_id"], checkpoint=checkpoint)
        return updates

    def inspect_outline(self, state: GraphState) -> dict[str, Any]:
        self._boundary(state, "Inspecting structure and proposing outline")
        revision = self.db.revision(state["revision_id"])
        # The proposed outline is evidence-bound to current heading blocks. Model
        # planning can change levels within each bounded outline/content window.
        return self._checkpoint(
            state, block_ids=state.get("block_ids") or [block.block_id for block in revision.blocks]
        )

    def select_window(self, state: GraphState) -> dict[str, Any]:
        job = self._boundary(state, "Selecting bounded context")
        profile = self._profile(job)
        revision = self.db.revision(state["revision_id"])
        by_id = {block.block_id: block for block in revision.blocks}
        cursor = state.get("cursor", 0)
        selected: list[str] = []
        used = token_estimate(self.prompt) + token_estimate(AgentReply.model_json_schema()) + 700
        while (
            cursor < len(state["block_ids"]) and len(selected) < self.settings.context_block_limit
        ):
            block_id = state["block_ids"][cursor]
            cursor += 1
            block = by_id.get(block_id)
            if block is None:
                continue
            size = token_estimate(compact_block(block))
            if used + size > profile.input_token_budget:
                if selected:
                    cursor -= 1
                    break
                issue = f"Block {block_id} exceeds the input budget and needs review."
                return self._checkpoint(
                    state,
                    cursor=cursor,
                    active_ids=[],
                    next_cursor=cursor,
                    issues=[*state.get("issues", []), issue],
                    finished=cursor >= len(state["block_ids"]),
                )
            selected.append(block_id)
            used += size
        return self._checkpoint(
            state,
            active_ids=selected,
            extra_ids=[],
            next_cursor=cursor,
            repair_attempt=0,
            tool_results=[],
            image_keys=[],
            needs_context=False,
            errors=[],
            finished=not selected,
        )

    def plan(self, state: GraphState) -> dict[str, Any]:
        job = self._boundary(state, "Inspecting context and proposing structured edits")
        revision = self.db.revision(state["revision_id"])
        by_id = {block.block_id: block for block in revision.blocks}
        active_ids = list(dict.fromkeys(state["active_ids"] + state.get("extra_ids", [])))
        active = [by_id[block_id] for block_id in active_ids if block_id in by_id]
        if job.mode == "deterministic":
            reply = AgentReply(edits=deterministic_intents(revision, active))
            return self._checkpoint(state, reply=reply.model_dump(mode="json"))
        profile = self._profile(job)
        relevant = {
            section.section_id
            for section in revision.sections
            if set(section.block_ids).intersection(active_ids)
        }
        sections_by_id = {section.section_id: section for section in revision.sections}
        for section_id in list(relevant):
            parent = sections_by_id[section_id].parent_section_id
            while parent:
                relevant.add(parent)
                parent = sections_by_id[parent].parent_section_id
        outline = [
            {
                "id": section.section_id,
                "title": section.title[:100],
                "extracted_level": section.level,
                "proposed_level": proposed_heading_level(by_id[section.heading_block_id]),
                "heading_block_id": section.heading_block_id,
            }
            for section in sorted(
                revision.sections, key=lambda section: section.section_id not in relevant
            )
            if section.section_id in relevant or section.parent_section_id is None
        ]
        context = {
            "document_id": revision.document_id,
            "revision_id": revision.revision_id,
            "outline": outline[:12],
            "outline_total": len(outline),
            "active_blocks": [compact_block(block) for block in active],
            "allowed_target_block_ids": [block.block_id for block in active],
            "assets": [{"id": asset.asset_id, "uri": asset.uri} for asset in revision.assets[:30]],
            "validation_errors": state.get("errors", [])[-10:],
            "tool_results": state.get("tool_results", [])[-2:],
            "tools": ["read_blocks", "read_neighbors", "read_page", "read_outline", "inspect_crop"],
        }
        system = (
            self.prompt
            + "\nReturn JSON matching this schema.\n"
            + json.dumps(AgentReply.model_json_schema())
        )
        messages = [
            ProviderMessage(role=MessageRole.SYSTEM, content=system),
            ProviderMessage(role=MessageRole.USER, content=json.dumps(context, ensure_ascii=False)),
        ]
        estimate = token_estimate([message.model_dump(mode="json") for message in messages])
        estimate += 2048 * len(state.get("image_keys", []))
        if estimate > profile.input_token_budget:
            raise BudgetExceeded(
                "Instructions, outline, tools, and block context exceed the input budget."
            )
        processing = ProcessingSnapshot(
            pipeline_version="application-1",
            config_version="models-v1",
            provider=profile.provider,
            model_id=profile.model_id,
            model_profile_id=profile.profile_id,
            data_classification=revision.processing.data_classification,
            data_residency=profile.data_residency.value,
            prompt_id=self.prompt_id,
            prompt_version=self.prompt_version,
            prompt_sha256=digest(self.prompt),
            parameters={
                "requested_context_tokens": profile.requested_context_tokens,
                "input_budget": profile.input_token_budget,
                "output_budget": profile.output_token_budget,
                "temperature": "provider_default"
                if profile.provider.value in {"deepseek", "openai"}
                else 0,
                "reasoning": (
                    profile.reasoning_effort or "provider_default"
                    if profile.provider.value == "openai"
                    else "disabled"
                ),
                "model_called": True,
                "profile_sha256": digest(
                    json.dumps(profile.model_dump(mode="json"), sort_keys=True)
                ),
                "timeout_seconds": profile.timeout_seconds,
                "max_concurrency": profile.max_concurrency,
                "max_retries": profile.max_retries,
                "max_repair_attempts": self.settings.max_repair_attempts,
                "max_tool_calls": self.settings.max_tool_calls,
                "context_block_limit": self.settings.context_block_limit,
                "max_model_calls": self.settings.max_calls_per_run,
                "max_run_seconds": self.settings.max_run_seconds,
                "document_budget": job.budget_amount,
                "budget_currency": job.currency,
            },
            source_mapping_version="1.0.0",
            created_with="langgraph-correction-agent",
        )
        request = ModelRequest(
            call_id=identifier("request"),
            workflow_run_id=job.id,
            node_id="repair_window" if state.get("repair_attempt", 0) else "correct_window",
            document_id=revision.document_id,
            input_revision_id=revision.revision_id,
            model_profile_id=profile.profile_id,
            messages=messages,
            response_schema=AgentReply.model_json_schema(),
            max_input_tokens=profile.input_token_budget,
            max_output_tokens=profile.output_token_budget,
            metadata={
                "images": self._image_data(state.get("image_keys", [])),
                "window_id": f"window_{state.get('cursor', 0)}",
                "document_sha256": revision.content_sha256,
                "deadline_monotonic": self.started + self.settings.max_run_seconds,
                "token_estimation": {
                    "method": "utf8_bytes_divided_by_two_plus_headroom",
                    "estimated": estimate,
                },
            },
        )
        planned_processing = processing.model_dump(mode="json")
        planned_processing["parameters"]["model_called"] = False
        self._checkpoint(state, processing=planned_processing)
        response = self.gateway.complete(
            request, profile, processing, repair_attempt=state.get("repair_attempt", 0)
        )
        try:
            reply = AgentReply.model_validate_json(response.output_text)
        except ValueError as error:
            self.gateway.validation_outcome(
                response.ledger_call_id, "invalid_json", str(error)[:1500]
            )
            return self._checkpoint(
                state,
                reply={},
                errors=[f"Invalid structured reply: {str(error)[:1500]}"],
                processing=processing.model_dump(mode="json"),
                call_id=response.ledger_call_id or "",
            )
        return self._checkpoint(
            state,
            reply=reply.model_dump(mode="json"),
            errors=[],
            processing=processing.model_dump(mode="json"),
            call_id=response.ledger_call_id or "",
        )

    def _image_data(self, keys: list[str]) -> list[str]:
        import base64

        from agentic_doc_correction.storage import LocalArtifactStore

        store = LocalArtifactStore(self.settings.artifact_root)
        return [base64.b64encode(store.read(key)).decode("ascii") for key in keys]

    def _read_tool(
        self, request: EvidenceRequest, revision: DocumentRevision, run_id: str
    ) -> tuple[set[str], dict[str, Any], str | None]:
        import io
        from contextlib import closing

        import pypdfium2 as pdfium

        from agentic_doc_correction.storage import LocalArtifactStore

        by_id = {block.block_id: block for block in revision.blocks}
        selected: set[str] = set()
        result: dict[str, Any] = {
            "tool": request.tool,
            "block_ids": request.block_ids,
            "page_index": request.page_index,
        }
        image_key = None
        if request.tool == "read_blocks":
            selected.update(block_id for block_id in request.block_ids if block_id in by_id)
            result["missing_block_ids"] = sorted(set(request.block_ids) - by_id.keys())
        elif request.tool == "read_neighbors":
            for block_id in request.block_ids:
                block = by_id.get(block_id)
                if block:
                    selected.update(
                        item.block_id
                        for item in revision.blocks[
                            max(0, block.order_index - 2) : block.order_index + 3
                        ]
                    )
        elif request.tool == "read_outline":
            result["outline"] = [
                {"title": section.title, "heading_block_id": section.heading_block_id}
                for section in revision.sections[:20]
            ]
        else:
            selected.update(
                block.block_id
                for block in revision.blocks
                if any(
                    fragment.page_index == request.page_index for fragment in block.source_fragments
                )
            )
            with self.db.sessions() as session:
                document = session.get(DocumentRow, revision.document_id)
            if (
                document is None
                or request.page_index is None
                or not 0 <= request.page_index < document.page_count
            ):
                result["error"] = "The requested PDF page is unavailable."
            else:
                store = LocalArtifactStore(self.settings.artifact_root)
                with (
                    pdfium.PdfDocument(store.read(document.original_pdf_key)) as pdf,
                    closing(pdf[request.page_index]) as page,
                    closing(page.get_textpage()) as text_page,
                ):
                    text = text_page.get_text_range()
                    result["pdf_text"] = text[:1500]
                    result["text_truncated"] = len(text) > 1500
                    if request.tool == "inspect_crop":
                        profile = self._profile(self.db.job(run_id))
                        if profile.supports_vision:
                            scale = min(1, 900 / max(page.get_width(), page.get_height()))
                            bitmap = page.render(scale=scale)
                            buffer = io.BytesIO()
                            bitmap.to_pil().save(buffer, format="PNG")
                            bitmap.close()
                            image_key = store.put(buffer.getvalue())
                            result["vision"] = "Rendered source page attached."
                        else:
                            result["vision"] = (
                                "This profile has no vision input. Source text is supplied."
                            )
        result["returned_block_ids"] = sorted(selected)[:12]
        with self.db.transaction() as session:
            job = session.get(JobRow, run_id)
            if job is not None:
                job.events = [*job.events, {"at": now(), "kind": "evidence_tool", **result}][-500:]
        return selected, result, image_key

    def apply_validate(self, state: GraphState) -> dict[str, Any]:
        self._boundary(state, "Validating evidence and applying edits")
        revision = self.db.revision(state["revision_id"])
        errors = state.get("errors", [])
        if not state.get("reply"):
            return self._checkpoint(
                state, errors=errors or ["No valid proposal was returned."], needs_context=False
            )
        reply = AgentReply.model_validate(state["reply"])
        if reply.evidence_requests and state.get("tool_count", 0) < self.settings.max_tool_calls:
            self.gateway.validation_outcome(state.get("call_id"), "evidence_requested")
            extra = set(state.get("extra_ids", []))
            results = list(state.get("tool_results", []))
            image_keys = list(state.get("image_keys", []))
            requests = reply.evidence_requests[
                : self.settings.max_tool_calls - state.get("tool_count", 0)
            ]
            for request in requests:
                block_ids, tool_result, image_key = self._read_tool(
                    request, revision, state["run_id"]
                )
                extra.update(block_ids)
                results.append(tool_result)
                if image_key is not None and len(image_keys) < 1:
                    image_keys.append(image_key)
            return self._checkpoint(
                state,
                extra_ids=sorted(extra),
                tool_count=state.get("tool_count", 0) + len(requests),
                tool_results=results,
                image_keys=image_keys,
                needs_context=True,
                errors=[],
                phase="plan",
            )
        if reply.evidence_requests:
            reply.unresolved_issues.append(
                "The evidence-tool budget was exhausted. Further requests need review."
            )
        operations = []
        try:
            active_ids = set(state["active_ids"] + state.get("extra_ids", []))
            operations = [
                make_operation(intent, revision, sequence, active_ids)
                for sequence, intent in enumerate(reply.edits)
            ]
            proposal = CorrectionProposal(
                proposal_id=identifier("proposal"),
                document_id=revision.document_id,
                base_revision_id=revision.revision_id,
                prompt_id=self.prompt_id,
                prompt_version=self.prompt_version,
                prompt_sha256=digest(self.prompt),
                operations=operations,
                created_at=now(),
            )
            result_id = (
                "rev_"
                + digest(
                    revision.revision_id
                    + ":"
                    + ":".join(operation.operation_id for operation in operations)
                )[:32]
            )
            result = apply_proposal(revision, proposal, result_id) if operations else revision
            updates = {
                "revision_id": result.revision_id,
                "errors": [],
                "issues": state.get("issues", []) + reply.unresolved_issues,
                "cursor": state["next_cursor"],
                "reply": {},
                "needs_context": False,
                "phase": "select_window",
            }
            with self.db.transaction() as session:
                for operation in operations:
                    accepted = operation.model_copy(
                        update={
                            "status": EditStatus.APPLIED,
                            "result_revision_id": result.revision_id,
                        }
                    )
                    audit_id = (
                        "audit_" + digest(state["run_id"] + ":" + operation.operation_id)[:32]
                    )
                    if session.get(AuditRow, audit_id) is not None:
                        continue
                    session.add(
                        AuditRow(
                            id=audit_id,
                            job_id=state["run_id"],
                            document_id=revision.document_id,
                            payload=accepted.model_dump(mode="json"),
                        )
                    )
                self.db.save_revision(session, result)
                stored_job = session.get(JobRow, state["run_id"])
                if stored_job is None:
                    raise ValueError("run is unavailable")
                stored_job.checkpoint = {**state, **updates}
                if reply.outline_notes:
                    stored_job.events = [
                        *stored_job.events,
                        {"at": now(), "kind": "outline_notes", "notes": reply.outline_notes},
                    ][-500:]
            self.gateway.validation_outcome(state.get("call_id"), "accepted")
            return updates
        except (ValueError, KeyError, TypeError) as error:
            reason = str(error)[:1500]
            self.gateway.validation_outcome(state.get("call_id"), "rejected", reason)
            with self.db.transaction() as session:
                for intent in reply.edits:
                    session.add(
                        AuditRow(
                            id=identifier("audit"),
                            job_id=state["run_id"],
                            document_id=revision.document_id,
                            payload={
                                "status": "rejected",
                                "intent": intent.model_dump(mode="json"),
                                "reason": reason,
                                "base_revision_id": revision.revision_id,
                            },
                        )
                    )
            return self._checkpoint(state, errors=[reason], needs_context=False, phase="repair")

    def repair(self, state: GraphState) -> dict[str, Any]:
        attempt = state.get("repair_attempt", 0) + 1
        if attempt > self.settings.max_repair_attempts:
            return self._checkpoint(
                state,
                issues=state.get("issues", []) + state.get("errors", []),
                errors=[],
                cursor=state["next_cursor"],
                repair_attempt=attempt,
                reply={},
            )
        return self._checkpoint(state, repair_attempt=attempt)

    def reconcile_export(self, state: GraphState) -> dict[str, Any]:
        self._boundary(state, "Reconciling section boundaries and preparing export")
        revision = self.db.revision(state["revision_id"])
        payload = revision.model_dump(mode="json")
        job = self.db.job(state["run_id"])
        if state.get("processing"):
            payload["processing"] = state["processing"]
        else:
            payload["processing"]["parameters"].update(model_called=False, execution_kind=job.mode)
            payload["processing"]["created_with"] = (
                "deterministic-correction-baseline"
                if job.mode == "deterministic"
                else "langgraph-correction-agent"
            )
        payload["metadata"].update(
            execution_kind=job.mode, run_id=job.id, requested_profile_id=job.profile_id
        )
        with self.db.sessions() as session:
            from agentic_doc_correction.persistence import CallRow

            payload["model_call_ids"] = list(
                session.scalars(select(CallRow.id).where(CallRow.job_id == job.id))
            )
        payload["processing"]["parameters"]["model_called"] = bool(payload["model_call_ids"])
        # A final immutable revision owns reconciliation findings and run configuration.
        revision_id = "rev_" + digest(job.id + ":final")[:32]
        payload.update(
            revision_id=revision_id,
            parent_revision_id=revision.revision_id,
            revision_number=revision.revision_number + 1,
            created_at=now(),
            status="corrected",
        )
        for block in payload["blocks"]:
            block["revision_id"] = revision_id
        payload["sections"] = [
            section.model_dump(mode="json")
            for section in derive_sections(
                [DocumentBlock.model_validate(block) for block in payload["blocks"]],
                revision_id,
                revision.sections,
            )
        ]
        payload["validation_findings"] = []
        result = DocumentRevision.model_validate(payload)
        findings = revision_findings(result)
        for issue in state.get("issues", []):
            if result.blocks:
                findings.append(
                    ValidationFinding(
                        finding_id=identifier("finding"),
                        document_id=result.document_id,
                        revision_id=revision_id,
                        code="AGENT_REVIEW_REQUIRED",
                        category="model",
                        severity="warning",
                        status="open",
                        message=issue[:4000],
                        evidence=[
                            EvidenceAnchor(
                                evidence_id=identifier("ev"),
                                block_ids=[result.blocks[0].block_id],
                                rationale="Unresolved correction or exhausted budget.",
                            )
                        ],
                        validator_version="application-v1",
                        created_at=now(),
                    )
                )
        result = result.model_copy(update={"validation_findings": findings})
        with self.db.transaction() as session:
            self.db.save_revision(session, result)
            document = session.get(DocumentRow, result.document_id)
            if document is None:
                raise ValueError("document was removed during processing")
            document.current_revision_id = result.revision_id
            stored_job = session.get(JobRow, job.id)
            if stored_job is None:
                raise ValueError("run was removed during processing")
            stored_job.status = "review_required" if findings else "completed"
            stored_job.result_revision_id = result.revision_id
            stored_job.progress = 100
            stored_job.stage = "Ready for review"
            stored_job.updated_at = now()
            stored_job.checkpoint = {
                **state,
                "finished": True,
                "revision_id": result.revision_id,
                "phase": "complete",
            }
        return {"finished": True, "revision_id": result.revision_id, "phase": "complete"}

    def _durable_node(
        self, name: str, function: Callable[[GraphState], dict[str, Any]]
    ) -> GraphNode:
        def invoke(state: GraphState) -> dict[str, Any]:
            updates = function(state)
            merged = {**state, **updates}
            phase = {
                "inspect_outline": "select_window",
                "plan": "apply_validate",
                "reconcile_export": "complete",
            }.get(name)
            if name == "select_window":
                phase = (
                    "reconcile_export"
                    if merged.get("finished")
                    else ("plan" if merged.get("active_ids") else "select_window")
                )
            elif name == "apply_validate":
                phase = (
                    "plan"
                    if merged.get("needs_context")
                    else ("repair" if merged.get("errors") else "select_window")
                )
            elif name == "repair":
                phase = "plan" if merged.get("errors") else "select_window"
            updates["phase"] = phase
            self.db.update_job(state["run_id"], checkpoint={**merged, "phase": phase})
            return updates

        return invoke

    def execute(self, job_id: str) -> None:
        job = self.db.job(job_id)
        if job.status in {"completed", "review_required", "cancelled"}:
            return
        state: GraphState = (
            cast(GraphState, job.checkpoint)
            if job.checkpoint
            else {
                "run_id": job_id,
                "revision_id": job.base_revision_id,
                "cursor": 0,
                "issues": [],
                "tool_count": 0,
            }
        )
        self.db.update_job(job_id, status="running", error=None, error_kind=None)
        graph = StateGraph(GraphState)
        for name, function in (
            ("inspect_outline", self.inspect_outline),
            ("select_window", self.select_window),
            ("plan", self.plan),
            ("apply_validate", self.apply_validate),
            ("repair", self.repair),
            ("reconcile_export", self.reconcile_export),
        ):
            graph.add_node(name, self._durable_node(name, function))
        graph.add_conditional_edges(START, lambda current: current.get("phase", "inspect_outline"))
        graph.add_edge("inspect_outline", "select_window")
        graph.add_conditional_edges(
            "select_window",
            lambda current: (
                "reconcile_export"
                if current.get("finished")
                else ("plan" if current.get("active_ids") else "select_window")
            ),
        )
        graph.add_edge("plan", "apply_validate")
        graph.add_conditional_edges(
            "apply_validate",
            lambda current: (
                "plan"
                if current.get("needs_context")
                else ("repair" if current.get("errors") else "select_window")
            ),
        )
        graph.add_conditional_edges(
            "repair", lambda current: "plan" if current.get("errors") else "select_window"
        )
        graph.add_edge("reconcile_export", END)
        try:
            graph.compile().invoke(
                state,
                {
                    "recursion_limit": max(
                        100,
                        len(state.get("block_ids", [])) * 8 + self.settings.max_calls_per_run * 12,
                    )
                },
            )
        except InterruptedError as error:
            self.db.update_job(job_id, status="cancelled", error=str(error), error_kind="cancelled")
        except BudgetExceeded as error:
            state = cast(GraphState, self.db.job(job_id).checkpoint) or state
            state["issues"] = [*state.get("issues", []), str(error)]
            self.reconcile_export(state)
        except Exception as error:
            self.db.update_job(
                job_id,
                status="failed",
                error=str(error)[:2000],
                error_kind="provider"
                if type(error).__name__ == "ProviderFailure"
                else ("configuration" if isinstance(error, ValueError) else "infrastructure"),
            )
