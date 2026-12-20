from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from pydantic import ValidationError

from agentic_doc_correction.contracts import (
    BoundingBox,
    CorrectionProposal,
    DocumentSnapshot,
    EditOperation,
    SourceFragment,
)
from agentic_doc_correction.validation import validate_proposal_against_revision


@pytest.mark.parametrize(
    "box",
    [
        {"x0": 10, "x1": 5, "y0": 0, "y1": 10},
        {"x0": -1, "x1": 5, "y0": 0, "y1": 10},
        {"x0": 0, "x1": 5, "y0": 10, "y1": 10},
        {"x0": 0, "x1": float("inf"), "y0": 0, "y1": 10},
    ],
)
def test_invalid_boxes(box: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        BoundingBox.model_validate(box)


@pytest.mark.parametrize(
    "change",
    [
        {"page_index": -1},
        {"page_frame": {"width_pt": 612, "height_pt": 792, "rotation_degrees": 45}},
        {"bbox": {"x0": 0, "x1": 613, "y0": 0, "y1": 10}},
        {"mapping_precision": "exact", "bbox": None},
        {"mapping_precision": "unresolved", "bbox": None},
        {"mapping_precision": "section_only"},
    ],
)
def test_invalid_source_locations(raw_payload: dict[str, Any], change: dict[str, Any]) -> None:
    fragment = deepcopy(raw_payload["revision"]["blocks"][0]["source_fragments"][0])
    fragment.update(change)
    with pytest.raises(ValidationError):
        SourceFragment.model_validate(fragment)


def test_unresolved_source_is_explicit(raw_payload: dict[str, Any]) -> None:
    fragment = raw_payload["revision"]["blocks"][0]["source_fragments"][0]
    fragment.update(
        mapping_precision="unresolved",
        bbox=None,
        unresolved_reason="Extractor supplied the page but no trustworthy location.",
    )
    result = SourceFragment.model_validate(fragment)
    assert result.bbox is None
    assert result.unresolved_reason
    assert result.page_index == 0
    assert result.printed_page_label == "1"


@pytest.mark.parametrize(
    "kind",
    [
        "document_owner",
        "revision_owner",
        "fragment_owner",
        "missing_block",
        "missing_parent",
        "duplicate_block",
        "block_order",
        "section_order",
        "level",
        "mapping_version",
        "self_parent",
        "content_hash",
        "unknown_field",
        "fragment_conflict",
        "image_hash",
    ],
)
def test_revision_rejects_inconsistent_records(
    corrected_payload: dict[str, Any], kind: str
) -> None:
    revision = corrected_payload["revision"]
    if kind == "document_owner":
        revision["document_id"] = "doc_another"
    elif kind == "revision_owner":
        revision["blocks"][0]["revision_id"] = "rev_another"
    elif kind == "fragment_owner":
        revision["blocks"][0]["source_fragments"][0]["document_id"] = "doc_another"
    elif kind == "missing_block":
        revision["sections"][0]["block_ids"].append("blk_missing")
    elif kind == "missing_parent":
        revision["sections"][0]["parent_section_id"] = "sec_missing"
    elif kind == "duplicate_block":
        revision["blocks"][1]["block_id"] = revision["blocks"][0]["block_id"]
    elif kind == "block_order":
        revision["blocks"][1]["order_index"] = 0
    elif kind == "section_order":
        revision["sections"][0]["block_ids"].reverse()
    elif kind == "level":
        revision["sections"][0]["level"] = 4
    elif kind == "mapping_version":
        revision["source_mapping_version"] = "2.0.0"
    elif kind == "self_parent":
        revision["parent_revision_id"] = revision["revision_id"]
    elif kind == "content_hash":
        revision["blocks"][0]["markdown"] += " changed"
    elif kind == "unknown_field":
        revision["unknown"] = True
    elif kind == "fragment_conflict":
        duplicate = deepcopy(revision["blocks"][0]["source_fragments"][0])
        duplicate["bbox"]["x0"] += 1
        revision["blocks"][1]["source_fragments"].append(duplicate)
    elif kind == "image_hash":
        revision["assets"][0]["sha256"] = "a" * 64
    with pytest.raises(ValidationError):
        DocumentSnapshot.model_validate(corrected_payload)


def test_cross_page_join_retains_all_sources(corrected_payload: dict[str, Any]) -> None:
    snapshot = DocumentSnapshot.model_validate(corrected_payload)
    block = next(
        block for block in snapshot.revision.blocks if block.block_id == "blk_s2_notice_p1"
    )
    assert [fragment.page_index for fragment in block.source_fragments] == [0, 1]
    assert [fragment.fragment_id for fragment in block.source_fragments] == [
        "frag_s2_notice_p1",
        "frag_s2_notice_p2",
    ]


def test_fixture_proposal_matches_base(
    raw_payload: dict[str, Any], proposal_payload: dict[str, Any]
) -> None:
    validate_proposal_against_revision(
        CorrectionProposal.model_validate(proposal_payload),
        DocumentSnapshot.model_validate(raw_payload).revision,
    )


@pytest.mark.parametrize("kind", ["stale_hash", "missing_block", "content_change", "source_loss"])
def test_proposal_semantics_reject_unsafe_edits(
    raw_payload: dict[str, Any], proposal_payload: dict[str, Any], kind: str
) -> None:
    operation = proposal_payload["operations"][4]
    if kind == "stale_hash":
        operation["preconditions"]["expected_content_sha256"] = "a" * 64
    elif kind == "missing_block":
        operation["preconditions"]["required_block_ids"].append("blk_missing")
    elif kind == "content_change":
        operation["payload"]["new_markdown"] = operation["payload"]["new_markdown"].replace(
            "thirty (30)", "sixty (60)"
        )
    elif kind == "source_loss":
        operation["payload"]["source_fragment_ids"] = ["frag_s2_notice_p1"]
        operation["preconditions"]["required_source_fragment_ids"] = ["frag_s2_notice_p1"]
        operation["evidence"][0]["source_fragment_ids"] = ["frag_s2_notice_p1"]
    proposal = CorrectionProposal.model_validate(proposal_payload)
    with pytest.raises(ValueError):
        validate_proposal_against_revision(
            proposal, DocumentSnapshot.model_validate(raw_payload).revision
        )


@pytest.mark.parametrize("kind", ["payload_type", "evidence", "sequence", "result_revision"])
def test_edit_contract_rejects_malformed_proposals(
    proposal_payload: dict[str, Any], kind: str
) -> None:
    operation = proposal_payload["operations"][1]
    if kind == "payload_type":
        operation["edit_type"] = "merge_blocks"
    elif kind == "evidence":
        operation["evidence"] = []
    elif kind == "sequence":
        operation["sequence"] = 100
    else:
        operation["result_revision_id"] = operation["base_revision_id"]
    with pytest.raises(ValidationError):
        CorrectionProposal.model_validate(proposal_payload)


def test_numbering_requires_audit_and_cited_source(proposal_payload: dict[str, Any]) -> None:
    operation = deepcopy(proposal_payload["operations"][1])
    operation.update(
        edit_type="renumber_section",
        payload={
            "edit_type": "renumber_section",
            "section_id": "sec_fees",
            "old_label": "2",
            "new_label": "3",
            "rationale": "Source correction evidence required.",
        },
    )
    operation["preconditions"]["required_section_ids"] = ["sec_fees"]
    with pytest.raises(ValidationError, match="audit record"):
        EditOperation.model_validate(operation)
    operation["audit"] = {
        "actor": "fixture-reviewer",
        "rationale": "Confirmed against original PDF.",
        "created_at": operation["created_at"],
        "evidence_ids": [operation["evidence"][0]["evidence_id"]],
    }
    assert EditOperation.model_validate(operation).audit is not None
    operation["evidence"][0]["source_fragment_ids"] = []
    with pytest.raises(ValidationError, match="cite source fragment"):
        EditOperation.model_validate(operation)
