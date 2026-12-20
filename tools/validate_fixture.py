"""Validate the synthetic fixture's integrity, mappings, and reviewed expectations."""

from __future__ import annotations

import hashlib
import json
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import pypdfium2 as pdfium  # noqa: E402
from jsonschema import Draft202012Validator  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from agentic_doc_correction.contracts import (  # noqa: E402
    BlockType,
    CorrectionProposal,
    DocumentSnapshot,
    EditStatus,
    MappingPrecision,
    ValidationFinding,
)
from agentic_doc_correction.validation import validate_proposal_against_revision  # noqa: E402

FIXTURE_DIR = ROOT / "fixtures" / "dev" / "synthetic-contract-v1"
SCHEMA_DIR = ROOT / "schemas" / "generated"
RAW_REVISION_ID = "rev_synthetic_raw_v1"
CORRECTED_REVISION_ID = "rev_synthetic_corrected_v1"


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_and_schema_validate(path: Path, schema_name: str) -> Any:
    payload = load_json(path)
    schema = load_json(SCHEMA_DIR / schema_name)
    Draft202012Validator(schema).validate(payload)
    return payload


def assert_file_manifest(manifest: dict[str, Any]) -> None:
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("fixture manifest must list generated files")
    for relative, metadata in files.items():
        path = FIXTURE_DIR / relative
        if not path.is_file():
            raise ValueError(f"manifest file is missing: {relative}")
        content = path.read_bytes()
        if len(content) != metadata["size"]:
            raise ValueError(f"manifest size mismatch: {relative}")
        if sha256_bytes(content) != metadata["sha256"]:
            raise ValueError(f"manifest hash mismatch: {relative}")


def assert_pdf(pdf_path: Path, expected_pages: int) -> None:
    reader = PdfReader(pdf_path)
    if len(reader.pages) != expected_pages:
        raise ValueError("source.pdf page count does not match the manifest")
    for page in reader.pages:
        if float(page.cropbox.width) != 612 or float(page.cropbox.height) != 792:
            raise ValueError("source.pdf crop boxes do not match the canonical page frame")
        if page.rotation != 0:
            raise ValueError("the reviewed fixture uses unrotated pages")
        if not page.extract_text():
            raise ValueError("fixture PDF must contain selectable contractual text")


def assert_sources_match_pdf(snapshot: DocumentSnapshot) -> None:
    """Independently read actual PDF content at every mapped source rectangle."""
    with pdfium.PdfDocument(FIXTURE_DIR / "source.pdf") as pdf:
        for block in snapshot.revision.blocks:
            for fragment in block.source_fragments:
                bbox = fragment.bbox
                if bbox is None:
                    raise ValueError("the fixture requires known source boxes")
                with closing(pdf[fragment.page_index]) as page:
                    if block.block_type is BlockType.IMAGE:
                        images = [obj for obj in page.get_objects() if obj.type == 3]
                        target = (bbox.x0, 792 - bbox.y1, bbox.x1, 792 - bbox.y0)
                        if not any(
                            all(
                                abs(actual - expected) < 0.1
                                for actual, expected in zip(image.get_bounds(), target, strict=True)
                            )
                            for image in images
                        ):
                            raise ValueError("mapped image box does not match a PDF image object")
                        continue
                    with closing(page.get_textpage()) as text_page:
                        extracted = text_page.get_text_bounded(
                            left=bbox.x0,
                            bottom=792 - bbox.y1,
                            right=bbox.x1,
                            top=792 - bbox.y0,
                        )
                    text = " ".join(extracted.split())
                    if block.block_type is BlockType.TABLE:
                        cells = [
                            "Service level",
                            "Monthly availability",
                            "Core API",
                            "99.90%",
                            "Support portal",
                            "99.50%",
                        ]
                        if not all(cell in text for cell in cells):
                            raise ValueError("mapped table box lost a reviewed table cell")
                    elif " ".join((fragment.text_excerpt or "").split()) != text:
                        raise ValueError(
                            "source box does not contain the expected text for "
                            f"{fragment.fragment_id}"
                        )


def assert_revision_content(snapshot: DocumentSnapshot, markdown_path: Path) -> None:
    markdown = markdown_path.read_text(encoding="utf-8")
    if sha256_bytes(markdown.encode("utf-8")) != snapshot.revision.content_sha256:
        raise ValueError(
            f"{snapshot.revision.revision_id} content hash does not match {markdown_path.name}"
        )


def source_fragment_index(snapshot: DocumentSnapshot) -> dict[str, Any]:
    return {
        fragment.fragment_id: fragment
        for block in snapshot.revision.blocks
        for fragment in block.source_fragments
    }


def block_index(snapshot: DocumentSnapshot) -> dict[str, Any]:
    return {block.block_id: block for block in snapshot.revision.blocks}


def assert_cross_page_mapping(corrected: DocumentSnapshot) -> None:
    block = block_index(corrected).get("blk_s2_notice_p1")
    if block is None:
        raise ValueError("corrected mapping is missing the retained paragraph block")
    pages = [fragment.page_index for fragment in block.source_fragments]
    if pages != [0, 1]:
        raise ValueError("merged paragraph must preserve page 0 and page 1 source fragments")
    if len(block.source_fragments) < 2:
        raise ValueError("merged paragraph must retain multiple source fragments")
    for fragment in block.source_fragments:
        if fragment.mapping_precision is not MappingPrecision.EXACT or fragment.bbox is None:
            raise ValueError("cross-page fixture fragments must have exact bounding boxes")


def assert_operations(
    raw: DocumentSnapshot,
    corrected: DocumentSnapshot,
    proposal: CorrectionProposal,
) -> None:
    raw_blocks = block_index(raw)
    raw_fragments = source_fragment_index(raw)
    operation_ids = [operation.operation_id for operation in proposal.operations]
    if len(operation_ids) != len(set(operation_ids)):
        raise ValueError("operation IDs must be unique")
    if corrected.revision.applied_operation_ids != operation_ids:
        raise ValueError("corrected revision must record the proposal's applied operation IDs")
    for operation in proposal.operations:
        if operation.base_revision_id != RAW_REVISION_ID:
            raise ValueError("operation must target the raw fixture revision")
        if operation.result_revision_id != CORRECTED_REVISION_ID:
            raise ValueError("operation must produce the corrected fixture revision")
        if operation.status is not EditStatus.APPLIED:
            raise ValueError("fixture operations are expected to be applied")
        if operation.preconditions.expected_content_sha256 != raw.revision.content_sha256:
            raise ValueError("operation content precondition must match the raw revision")
        if not set(operation.preconditions.required_block_ids) <= set(raw_blocks):
            raise ValueError("operation references a block missing from the raw revision")
        if not set(operation.preconditions.required_source_fragment_ids) <= set(raw_fragments):
            raise ValueError("operation references a source fragment missing from the raw revision")
        if operation.idempotency_key is None:
            raise ValueError("fixture operations must demonstrate idempotency keys")


def assert_findings(raw: DocumentSnapshot, findings: list[ValidationFinding]) -> None:
    blocks = block_index(raw)
    fragments = source_fragment_index(raw)
    for finding in findings:
        if finding.revision_id != raw.revision.revision_id:
            raise ValueError("fixture finding targets the wrong revision")
        for evidence in finding.evidence:
            if not set(evidence.block_ids) <= set(blocks):
                raise ValueError("finding references a missing block")
            if not set(evidence.source_fragment_ids) <= set(fragments):
                raise ValueError("finding references a missing source fragment")


def validate_fixture() -> dict[str, int]:
    manifest = load_json(FIXTURE_DIR / "manifest.json")
    if manifest.get("expectation_origin") != "manually_specified_fixture_data":
        raise ValueError("fixture expectations must be marked as manually specified")
    if manifest.get("synthetic") is not True:
        raise ValueError("development fixture must be marked synthetic")
    assert_file_manifest(manifest)
    assert_pdf(FIXTURE_DIR / "source.pdf", int(manifest["page_count"]))

    raw_payload = load_and_schema_validate(
        FIXTURE_DIR / "raw.mapping.json", "document-snapshot.schema.json"
    )
    corrected_payload = load_and_schema_validate(
        FIXTURE_DIR / "expected.mapping.json", "document-snapshot.schema.json"
    )
    proposal_payload = load_and_schema_validate(
        FIXTURE_DIR / "expected.operations.json", "correction-proposal.schema.json"
    )
    findings_payload = load_json(FIXTURE_DIR / "expected.findings.json")

    raw = DocumentSnapshot.model_validate(raw_payload)
    corrected = DocumentSnapshot.model_validate(corrected_payload)
    proposal = CorrectionProposal.model_validate(proposal_payload)
    findings = [ValidationFinding.model_validate(item) for item in findings_payload]

    assert_revision_content(raw, FIXTURE_DIR / "raw.md")
    assert_revision_content(corrected, FIXTURE_DIR / "expected.md")
    assert_cross_page_mapping(corrected)
    assert_operations(raw, corrected, proposal)
    validate_proposal_against_revision(proposal, raw.revision)
    assert_findings(raw, findings)
    for snapshot in (raw, corrected):
        if snapshot.document.original_pdf_sha256 != sha256_bytes(
            (FIXTURE_DIR / "source.pdf").read_bytes()
        ):
            raise ValueError("document PDF identity disagrees with the source artifact")
        assert_sources_match_pdf(snapshot)

    expected_markdown = (FIXTURE_DIR / "expected.md").read_text(encoding="utf-8")
    raw_markdown = (FIXTURE_DIR / "raw.md").read_text(encoding="utf-8")
    forbidden_furniture = (
        "Synthetic Infrastructure Services GmbH",
        "Synthetic fixture • Page",
    )
    if any(value in expected_markdown for value in forbidden_furniture):
        raise ValueError("expected Markdown still contains repeated page furniture")
    if not all(value in raw_markdown for value in forbidden_furniture):
        raise ValueError("raw Markdown does not exercise repeated page furniture")
    if "| Service level | Monthly availability |" not in expected_markdown:
        raise ValueError("expected Markdown lost the table")
    if "![Annex A reference architecture](assets/annex-a.png)" not in expected_markdown:
        raise ValueError("expected Markdown lost the image reference")
    expected_image = block_index(corrected)["blk_image"].image
    if expected_image is None or expected_image.sha256 is None:
        raise ValueError("corrected image block is unresolved")
    if sha256_bytes((FIXTURE_DIR / "assets" / "annex-a.png").read_bytes()) != expected_image.sha256:
        raise ValueError("corrected image hash does not match the fixture asset")
    headings = [block.heading_level for block in corrected.revision.blocks if block.heading_level]
    if headings != [1, 2, 2, 3, 3]:
        raise ValueError("corrected fixture heading hierarchy is not the reviewed hierarchy")

    return {
        "blocks_raw": len(raw.revision.blocks),
        "blocks_corrected": len(corrected.revision.blocks),
        "sections": len(corrected.revision.sections),
        "operations": len(proposal.operations),
        "findings": len(findings),
    }


def main() -> int:
    summary = validate_fixture()
    print(
        "Fixture validation passed:", ", ".join(f"{key}={value}" for key, value in summary.items())
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
