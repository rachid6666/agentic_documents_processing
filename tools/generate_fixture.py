"""Render and write the manually specified synthetic foundation fixture."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


from agentic_doc_correction.contracts import (  # noqa: E402
    AssetReference,
    BlockType,
    BoundingBox,
    CorrectionProposal,
    Document,
    DocumentBlock,
    DocumentRevision,
    DocumentRevisionStatus,
    DocumentSnapshot,
    EditOperation,
    EditStatus,
    EditType,
    EvidenceAnchor,
    FindingCategory,
    FindingStatus,
    MappingPrecision,
    NumberingBasis,
    OriginalCoordinates,
    PageFrame,
    ProcessingSnapshot,
    ProviderName,
    Section,
    Severity,
    SourceFragment,
    ValidationFinding,
)
from agentic_doc_correction.contracts.edits import (  # noqa: E402
    MergeBlocksPayload,
    OperationPreconditions,
    RemovePageFurniturePayload,
    SetHeadingLevelPayload,
    UpdateImageReferencePayload,
)
from tools.fixture_content import (  # noqa: E402
    DEFINITIONS_MARKDOWN,
    EXPECTED_MARKDOWN,
    FOOTER_PAGE_1,
    FOOTER_PAGE_2,
    HEADER,
    IMAGE_BBOX,
    IMAGE_EXPECTED_MARKDOWN,
    IMAGE_RAW_MARKDOWN,
    NOTICE_MERGED,
    NOTICE_PART_1,
    NOTICE_PART_2,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    PAYMENT_MARKDOWN,
    PAYMENT_TIMING_MARKDOWN,
    RAW_MARKDOWN,
    SECTION_1_MARKDOWN,
    SECTION_2_1_EXPECTED_MARKDOWN,
    SECTION_2_1_RAW_MARKDOWN,
    SECTION_2_2_EXPECTED_MARKDOWN,
    SECTION_2_2_RAW_MARKDOWN,
    SECTION_2_EXPECTED_MARKDOWN,
    SECTION_2_RAW_MARKDOWN,
    SERVICE_CREDITS_MARKDOWN,
    TABLE_BBOX,
    TABLE_MARKDOWN,
    TITLE_MARKDOWN,
)
from tools.fixture_pdf import build_asset, render_pdf  # noqa: E402

FIXTURE_DIR = ROOT / "fixtures" / "dev" / "synthetic-contract-v1"
DOCUMENT_ID = "doc_synthetic_msa_v1"
RAW_REVISION_ID = "rev_synthetic_raw_v1"
CORRECTED_REVISION_ID = "rev_synthetic_corrected_v1"
CREATED_AT = "2026-11-28T09:55:00Z"
RAW_CREATED_AT = "2026-11-28T10:00:00Z"
PROPOSAL_CREATED_AT = "2026-11-28T10:03:00Z"
CORRECTED_CREATED_AT = "2026-11-28T10:05:00Z"
PROMPT_PATH = ROOT / "prompts" / "correction" / "v1" / "correct-document.md"
PROMPT_ID = "correction.document"
PROMPT_VERSION = "1.0.0"
FIXTURE_ID = "synthetic-contract-v1"

FIXTURE_README = """# Synthetic Contract Fixture v1

This is a **synthetic, manually specified development fixture**, not a model output and not a
client document. Its expected Markdown, mappings, operations, and findings were authored to
exercise the foundation contracts.

Contents:

- `source.pdf` - generated two-page PDF with real page positions.
- `raw.md` - deliberately flawed extraction-like Markdown.
- `expected.md` - manually specified corrected Markdown.
- `raw.mapping.json` - raw revision, stable block IDs, and source fragments.
- `expected.mapping.json` - corrected revision with cross-page source mappings.
- `expected.operations.json` - applied structured operations and revision preconditions.
- `expected.findings.json` - expected validation findings against the raw revision.
- `assets/annex-a.png` - the image embedded in the PDF and referenced by the corrected Markdown.
- `manifest.json` - hashes and reproducibility metadata.

The fixture covers an incorrect heading hierarchy, repeated page furniture, a paragraph split
across pages, a section beginning mid-page, a Markdown table, and an image reference repair. Boxes
use canonical PDF points with a top-left origin and a zero-based page index.

Regenerate from the repository root with:

```powershell
python tools/generate_fixture.py
python tools/validate_fixture.py
```

The generator is `tools/generate_fixture.py`; the manual source specification is
`tools/fixture_content.py`. The manifest records the expectation origin as
`manually_specified_fixture_data`.
"""


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def normalized_content(value: str) -> str:
    stripped = re.sub(r"^#{1,6}\s*", "", value.strip())
    return " ".join(stripped.split())


def content_fingerprint(value: str) -> str:
    return sha256_text(normalized_content(value))


def page_frame() -> PageFrame:
    return PageFrame(width_pt=PAGE_WIDTH, height_pt=PAGE_HEIGHT, rotation_degrees=0)


def fragment(
    fragment_id: str,
    page_index: int,
    bbox: tuple[float, float, float, float],
    excerpt: str,
    source_block_id: str,
) -> SourceFragment:
    return SourceFragment(
        fragment_id=fragment_id,
        document_id=DOCUMENT_ID,
        page_index=page_index,
        printed_page_label=str(page_index + 1),
        page_frame=page_frame(),
        bbox=BoundingBox(x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3]),
        mapping_precision=MappingPrecision.EXACT,
        source_block_id=source_block_id,
        text_excerpt=excerpt,
        original_coordinates=OriginalCoordinates(
            provider="synthetic-fixture",
            coordinate_system="pdf_bottom_left",
            unit="pt",
            raw_bbox=[bbox[0], PAGE_HEIGHT - bbox[3], bbox[2], PAGE_HEIGHT - bbox[1]],
            raw_payload={"note": "Actual drawing rectangle in the generated PDF user space."},
        ),
    )


def default_fragment_id(block_id: str) -> str:
    return "frag_" + block_id.removeprefix("blk_")


def make_block(
    revision_id: str,
    block_id: str,
    order_index: int,
    block_type: BlockType,
    markdown: str,
    page_index: int,
    bbox: tuple[float, float, float, float],
    *,
    heading_level: int | None = None,
    image: AssetReference | None = None,
    fragments: list[SourceFragment] | None = None,
    excerpt: str | None = None,
) -> DocumentBlock:
    source_fragments = fragments or [
        fragment(
            default_fragment_id(block_id),
            page_index,
            bbox,
            excerpt or normalized_content(markdown),
            block_id,
        )
    ]
    return DocumentBlock(
        block_id=block_id,
        document_id=DOCUMENT_ID,
        revision_id=revision_id,
        order_index=order_index,
        block_type=block_type,
        markdown=markdown,
        heading_level=heading_level,
        source_fragments=source_fragments,
        mapping_precision=MappingPrecision.EXACT,
        content_sha256=sha256_text(markdown),
        image=image,
    )


def section(
    section_id: str,
    revision_id: str,
    title: str,
    level: int,
    parent_section_id: str | None,
    order_index: int,
    block_ids: list[str],
    heading_block_id: str,
    numbering_label: str,
) -> Section:
    return Section(
        section_id=section_id,
        document_id=DOCUMENT_ID,
        revision_id=revision_id,
        title=title,
        level=level,
        parent_section_id=parent_section_id,
        order_index=order_index,
        block_ids=block_ids,
        heading_block_id=heading_block_id,
        numbering_label=numbering_label,
        numbering_basis=NumberingBasis.SOURCE,
        mapping_precision=MappingPrecision.EXACT,
    )


def build_raw_blocks() -> list[DocumentBlock]:
    return [
        make_block(
            RAW_REVISION_ID,
            "blk_page1_header",
            0,
            BlockType.PARAGRAPH,
            HEADER,
            0,
            (54, 22, 558, 44),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_page1_footer",
            1,
            BlockType.PARAGRAPH,
            FOOTER_PAGE_1,
            0,
            (54, 758, 558, 780),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_title",
            2,
            BlockType.HEADING,
            TITLE_MARKDOWN,
            0,
            (54, 66, 558, 96),
            heading_level=1,
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s1_heading",
            3,
            BlockType.HEADING,
            SECTION_1_MARKDOWN,
            0,
            (54, 114, 320, 142),
            heading_level=2,
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s1_para",
            4,
            BlockType.PARAGRAPH,
            DEFINITIONS_MARKDOWN,
            0,
            (54, 146, 558, 190),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s2_heading",
            5,
            BlockType.HEADING,
            SECTION_2_RAW_MARKDOWN,
            0,
            (54, 212, 360, 242),
            heading_level=3,
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s2_para",
            6,
            BlockType.PARAGRAPH,
            PAYMENT_MARKDOWN,
            0,
            (54, 246, 558, 292),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s2_notice_p1",
            7,
            BlockType.PARAGRAPH,
            NOTICE_PART_1,
            0,
            (54, 698, 558, 742),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_page2_header",
            8,
            BlockType.PARAGRAPH,
            HEADER,
            1,
            (54, 22, 558, 44),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s2_notice_p2",
            9,
            BlockType.PARAGRAPH,
            NOTICE_PART_2,
            1,
            (54, 58, 558, 102),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s21_heading",
            10,
            BlockType.HEADING,
            SECTION_2_1_RAW_MARKDOWN,
            1,
            (54, 112, 320, 140),
            heading_level=4,
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s21_para",
            11,
            BlockType.PARAGRAPH,
            PAYMENT_TIMING_MARKDOWN,
            1,
            (54, 144, 558, 200),
        ),
        make_block(
            RAW_REVISION_ID, "blk_service_table", 12, BlockType.TABLE, TABLE_MARKDOWN, 1, TABLE_BBOX
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s22_heading",
            13,
            BlockType.HEADING,
            SECTION_2_2_RAW_MARKDOWN,
            1,
            (54, 330, 360, 358),
            heading_level=4,
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_s22_para",
            14,
            BlockType.PARAGRAPH,
            SERVICE_CREDITS_MARKDOWN,
            1,
            (54, 362, 558, 408),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_image",
            15,
            BlockType.IMAGE,
            IMAGE_RAW_MARKDOWN,
            1,
            IMAGE_BBOX,
            image=AssetReference(
                asset_id="asset_annex_a_missing",
                uri="images/missing-annex-a.png",
                media_type="image/png",
                alt_text="Annex A reference architecture",
                resolved=False,
            ),
        ),
        make_block(
            RAW_REVISION_ID,
            "blk_page2_footer",
            16,
            BlockType.PARAGRAPH,
            FOOTER_PAGE_2,
            1,
            (54, 758, 558, 780),
        ),
    ]


def build_corrected_blocks(asset: AssetReference) -> list[DocumentBlock]:
    notice_fragments = [
        fragment("frag_s2_notice_p1", 0, (54, 698, 558, 742), NOTICE_PART_1, "blk_s2_notice_p1"),
        fragment("frag_s2_notice_p2", 1, (54, 58, 558, 102), NOTICE_PART_2, "blk_s2_notice_p2"),
    ]
    return [
        make_block(
            CORRECTED_REVISION_ID,
            "blk_title",
            0,
            BlockType.HEADING,
            TITLE_MARKDOWN,
            0,
            (54, 66, 558, 96),
            heading_level=1,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s1_heading",
            1,
            BlockType.HEADING,
            SECTION_1_MARKDOWN,
            0,
            (54, 114, 320, 142),
            heading_level=2,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s1_para",
            2,
            BlockType.PARAGRAPH,
            DEFINITIONS_MARKDOWN,
            0,
            (54, 146, 558, 190),
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s2_heading",
            3,
            BlockType.HEADING,
            SECTION_2_EXPECTED_MARKDOWN,
            0,
            (54, 212, 360, 242),
            heading_level=2,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s2_para",
            4,
            BlockType.PARAGRAPH,
            PAYMENT_MARKDOWN,
            0,
            (54, 246, 558, 292),
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s2_notice_p1",
            5,
            BlockType.PARAGRAPH,
            NOTICE_MERGED,
            0,
            (54, 698, 558, 742),
            fragments=notice_fragments,
            excerpt=NOTICE_MERGED,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s21_heading",
            6,
            BlockType.HEADING,
            SECTION_2_1_EXPECTED_MARKDOWN,
            1,
            (54, 112, 320, 140),
            heading_level=3,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s21_para",
            7,
            BlockType.PARAGRAPH,
            PAYMENT_TIMING_MARKDOWN,
            1,
            (54, 144, 558, 200),
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_service_table",
            8,
            BlockType.TABLE,
            TABLE_MARKDOWN,
            1,
            TABLE_BBOX,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s22_heading",
            9,
            BlockType.HEADING,
            SECTION_2_2_EXPECTED_MARKDOWN,
            1,
            (54, 330, 360, 358),
            heading_level=3,
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_s22_para",
            10,
            BlockType.PARAGRAPH,
            SERVICE_CREDITS_MARKDOWN,
            1,
            (54, 362, 558, 408),
        ),
        make_block(
            CORRECTED_REVISION_ID,
            "blk_image",
            11,
            BlockType.IMAGE,
            IMAGE_EXPECTED_MARKDOWN,
            1,
            IMAGE_BBOX,
            image=asset,
        ),
    ]


def build_raw_sections() -> list[Section]:
    return [
        section(
            "sec_definitions",
            RAW_REVISION_ID,
            "1. Definitions",
            2,
            None,
            0,
            ["blk_s1_heading", "blk_s1_para"],
            "blk_s1_heading",
            "1",
        ),
        section(
            "sec_fees",
            RAW_REVISION_ID,
            "2. Fees and Payment",
            3,
            None,
            1,
            ["blk_s2_heading", "blk_s2_para", "blk_s2_notice_p1", "blk_s2_notice_p2"],
            "blk_s2_heading",
            "2",
        ),
        section(
            "sec_payment_timing",
            RAW_REVISION_ID,
            "2.1 Payment Timing",
            4,
            "sec_fees",
            0,
            ["blk_s21_heading", "blk_s21_para", "blk_service_table"],
            "blk_s21_heading",
            "2.1",
        ),
        section(
            "sec_service_credits",
            RAW_REVISION_ID,
            "2.2 Service Credits",
            4,
            "sec_fees",
            1,
            ["blk_s22_heading", "blk_s22_para", "blk_image"],
            "blk_s22_heading",
            "2.2",
        ),
    ]


def build_corrected_sections() -> list[Section]:
    return [
        section(
            "sec_definitions",
            CORRECTED_REVISION_ID,
            "1. Definitions",
            2,
            None,
            0,
            ["blk_s1_heading", "blk_s1_para"],
            "blk_s1_heading",
            "1",
        ),
        section(
            "sec_fees",
            CORRECTED_REVISION_ID,
            "2. Fees and Payment",
            2,
            None,
            1,
            ["blk_s2_heading", "blk_s2_para", "blk_s2_notice_p1"],
            "blk_s2_heading",
            "2",
        ),
        section(
            "sec_payment_timing",
            CORRECTED_REVISION_ID,
            "2.1 Payment Timing",
            3,
            "sec_fees",
            0,
            ["blk_s21_heading", "blk_s21_para", "blk_service_table"],
            "blk_s21_heading",
            "2.1",
        ),
        section(
            "sec_service_credits",
            CORRECTED_REVISION_ID,
            "2.2 Service Credits",
            3,
            "sec_fees",
            1,
            ["blk_s22_heading", "blk_s22_para", "blk_image"],
            "blk_s22_heading",
            "2.2",
        ),
    ]


def raw_processing() -> ProcessingSnapshot:
    return ProcessingSnapshot(
        pipeline_version="0.1.0-foundation",
        config_version="foundation-2026-11-28",
        provider=ProviderName.MISTRAL,
        model_id="mistral-large-latest",
        model_profile_id="mistral_eu",
        data_classification="public",
        data_residency="eu",
        parameters={"fixture": True, "execution_kind": "manual_fixture", "model_called": False},
        source_mapping_version="1.0.0",
        created_with="synthetic-fixture-generator",
    )


def corrected_processing() -> ProcessingSnapshot:
    return ProcessingSnapshot(
        pipeline_version="0.1.0-foundation",
        config_version="foundation-2026-11-28",
        provider=ProviderName.OLLAMA,
        model_id="qwen3:4b",
        model_profile_id="qwen_local",
        data_classification="public",
        data_residency="local",
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        prompt_sha256=sha256_bytes(PROMPT_PATH.read_bytes()),
        parameters={"fixture": True, "execution_kind": "manual_fixture", "model_called": False},
        source_mapping_version="1.0.0",
        created_with="synthetic-fixture-generator",
    )


def build_document(pdf_sha256: str) -> Document:
    return Document(
        document_id=DOCUMENT_ID,
        title="Synthetic Infrastructure Services Agreement",
        original_pdf_uri="source.pdf",
        original_pdf_sha256=pdf_sha256,
        created_at=CREATED_AT,
        current_revision_id=CORRECTED_REVISION_ID,
        metadata={
            "fixture_id": FIXTURE_ID,
            "synthetic": True,
            "expectation_origin": "manually_specified_fixture_data",
        },
    )


def build_raw_revision(findings: list[ValidationFinding]) -> DocumentRevision:
    return DocumentRevision(
        revision_id=RAW_REVISION_ID,
        document_id=DOCUMENT_ID,
        revision_number=1,
        status=DocumentRevisionStatus.EXTRACTED,
        artifact_uri="raw.md",
        content_sha256=sha256_text(RAW_MARKDOWN),
        created_at=RAW_CREATED_AT,
        source_mapping_version="1.0.0",
        blocks=build_raw_blocks(),
        sections=build_raw_sections(),
        validation_findings=findings,
        processing=raw_processing(),
        metadata={
            "fixture_id": FIXTURE_ID,
            "expectation_origin": "manually_specified_fixture_data",
        },
    )


def build_corrected_revision(asset: AssetReference, operation_ids: list[str]) -> DocumentRevision:
    return DocumentRevision(
        revision_id=CORRECTED_REVISION_ID,
        document_id=DOCUMENT_ID,
        revision_number=2,
        parent_revision_id=RAW_REVISION_ID,
        status=DocumentRevisionStatus.CORRECTED,
        artifact_uri="expected.md",
        content_sha256=sha256_text(EXPECTED_MARKDOWN),
        created_at=CORRECTED_CREATED_AT,
        source_mapping_version="1.0.0",
        blocks=build_corrected_blocks(asset),
        sections=build_corrected_sections(),
        assets=[asset],
        applied_operation_ids=operation_ids,
        processing=corrected_processing(),
        metadata={
            "fixture_id": FIXTURE_ID,
            "expectation_origin": "manually_specified_fixture_data",
        },
    )


def build_findings() -> list[ValidationFinding]:
    return [
        ValidationFinding(
            finding_id="finding_heading_hierarchy",
            document_id=DOCUMENT_ID,
            revision_id=RAW_REVISION_ID,
            code="HEADING_HIERARCHY_INVALID",
            category=FindingCategory.STRUCTURE,
            severity=Severity.WARNING,
            status=FindingStatus.OPEN,
            message=(
                "Raw extraction uses heading levels that do not match the numbered section "
                "hierarchy."
            ),
            evidence=[
                EvidenceAnchor(
                    evidence_id="ev_heading_hierarchy",
                    block_ids=["blk_s2_heading", "blk_s21_heading", "blk_s22_heading"],
                    source_fragment_ids=["frag_s2_heading", "frag_s21_heading", "frag_s22_heading"],
                    excerpt="Heading levels 3 and 4 encode sections that should be levels 2 and 3.",
                    rationale=(
                        "Numbered sections 2, 2.1, and 2.2 establish the expected hierarchy in the "
                        "source page."
                    ),
                )
            ],
            validator_version="fixture-validator-v1",
            created_at=RAW_CREATED_AT,
        ),
        ValidationFinding(
            finding_id="finding_page_furniture",
            document_id=DOCUMENT_ID,
            revision_id=RAW_REVISION_ID,
            code="REPEATED_PAGE_FURNITURE",
            category=FindingCategory.STRUCTURE,
            severity=Severity.WARNING,
            status=FindingStatus.OPEN,
            message="Repeated page headers and footers appear as ordinary content blocks.",
            evidence=[
                EvidenceAnchor(
                    evidence_id="ev_page_furniture",
                    block_ids=[
                        "blk_page1_header",
                        "blk_page1_footer",
                        "blk_page2_header",
                        "blk_page2_footer",
                    ],
                    source_fragment_ids=[
                        "frag_page1_header",
                        "frag_page1_footer",
                        "frag_page2_header",
                        "frag_page2_footer",
                    ],
                    excerpt=(
                        "The same header appears on both pages; "
                        "page labels appear in repeated footer text."
                    ),
                    rationale="Each block is page furniture outside the contractual body.",
                )
            ],
            validator_version="fixture-validator-v1",
            created_at=RAW_CREATED_AT,
        ),
        ValidationFinding(
            finding_id="finding_split_paragraph",
            document_id=DOCUMENT_ID,
            revision_id=RAW_REVISION_ID,
            code="PARAGRAPH_SPLIT_ACROSS_PAGES",
            category=FindingCategory.CONTENT,
            severity=Severity.ERROR,
            status=FindingStatus.OPEN,
            message="One payment paragraph is split at a page boundary into two raw blocks.",
            evidence=[
                EvidenceAnchor(
                    evidence_id="ev_split_paragraph",
                    block_ids=["blk_s2_notice_p1", "blk_s2_notice_p2"],
                    source_fragment_ids=["frag_s2_notice_p1", "frag_s2_notice_p2"],
                    excerpt="... payment is due within | thirty (30) calendar days ...",
                    rationale=(
                        "The sentence is incomplete before the page break "
                        "and completes on the next page."
                    ),
                )
            ],
            validator_version="fixture-validator-v1",
            created_at=RAW_CREATED_AT,
        ),
        ValidationFinding(
            finding_id="finding_image_reference",
            document_id=DOCUMENT_ID,
            revision_id=RAW_REVISION_ID,
            code="IMAGE_REFERENCE_UNRESOLVED",
            category=FindingCategory.IMAGE,
            severity=Severity.ERROR,
            status=FindingStatus.OPEN,
            message="The raw image reference points to a missing extraction asset.",
            evidence=[
                EvidenceAnchor(
                    evidence_id="ev_image_reference",
                    block_ids=["blk_image"],
                    source_fragment_ids=["frag_image"],
                    excerpt=IMAGE_RAW_MARKDOWN,
                    rationale=(
                        "The generated fixture embeds assets/annex-a.png at the mapped image "
                        "position."
                    ),
                )
            ],
            validator_version="fixture-validator-v1",
            created_at=RAW_CREATED_AT,
        ),
    ]


def make_operation(
    operation_id: str,
    sequence: int,
    payload: Any,
    required_block_ids: list[str],
    required_section_ids: list[str],
    required_source_fragment_ids: list[str],
    evidence: EvidenceAnchor,
) -> EditOperation:
    operation = EditOperation(
        operation_id=operation_id,
        document_id=DOCUMENT_ID,
        base_revision_id=RAW_REVISION_ID,
        result_revision_id=CORRECTED_REVISION_ID,
        sequence=sequence,
        edit_type=payload.edit_type,
        payload=payload,
        preconditions=OperationPreconditions(
            expected_content_sha256=sha256_text(RAW_MARKDOWN),
            required_block_ids=required_block_ids,
            required_section_ids=required_section_ids,
            required_source_fragment_ids=required_source_fragment_ids,
        ),
        evidence=[evidence],
        status=EditStatus.APPLIED,
        created_at=PROPOSAL_CREATED_AT,
    )
    identity_payload = operation.model_dump(mode="json", exclude={"idempotency_key"})
    key = sha256_text(json.dumps(identity_payload, sort_keys=True, separators=(",", ":")))
    return operation.model_copy(update={"idempotency_key": key})


def build_operations() -> list[EditOperation]:
    before_merge = content_fingerprint(f"{NOTICE_PART_1} {NOTICE_PART_2}")
    after_merge = content_fingerprint(NOTICE_MERGED)
    return [
        make_operation(
            "op_remove_page_furniture",
            0,
            RemovePageFurniturePayload(
                edit_type=EditType.REMOVE_PAGE_FURNITURE,
                block_ids=[
                    "blk_page1_header",
                    "blk_page1_footer",
                    "blk_page2_header",
                    "blk_page2_footer",
                ],
                reason_code="mixed_page_furniture",
            ),
            ["blk_page1_header", "blk_page1_footer", "blk_page2_header", "blk_page2_footer"],
            [],
            ["frag_page1_header", "frag_page1_footer", "frag_page2_header", "frag_page2_footer"],
            EvidenceAnchor(
                evidence_id="ev_remove_page_furniture",
                block_ids=[
                    "blk_page1_header",
                    "blk_page1_footer",
                    "blk_page2_header",
                    "blk_page2_footer",
                ],
                source_fragment_ids=[
                    "frag_page1_header",
                    "frag_page1_footer",
                    "frag_page2_header",
                    "frag_page2_footer",
                ],
                rationale="The same header and page-specific footer text repeat outside the body.",
            ),
        ),
        make_operation(
            "op_fix_section_2_heading",
            1,
            SetHeadingLevelPayload(
                edit_type=EditType.SET_HEADING_LEVEL,
                block_id="blk_s2_heading",
                old_level=3,
                new_level=2,
            ),
            ["blk_s2_heading"],
            [],
            ["frag_s2_heading"],
            EvidenceAnchor(
                evidence_id="ev_fix_section_2_heading",
                block_ids=["blk_s2_heading"],
                source_fragment_ids=["frag_s2_heading"],
                excerpt="### 2. Fees and Payment",
                rationale="The numbered level-2 section begins halfway through the source page.",
            ),
        ),
        make_operation(
            "op_fix_section_2_1_heading",
            2,
            SetHeadingLevelPayload(
                edit_type=EditType.SET_HEADING_LEVEL,
                block_id="blk_s21_heading",
                old_level=4,
                new_level=3,
            ),
            ["blk_s21_heading"],
            [],
            ["frag_s21_heading"],
            EvidenceAnchor(
                evidence_id="ev_fix_section_2_1_heading",
                block_ids=["blk_s21_heading"],
                source_fragment_ids=["frag_s21_heading"],
                excerpt="#### 2.1 Payment Timing",
                rationale="The numbered subsection is one level below section 2.",
            ),
        ),
        make_operation(
            "op_fix_section_2_2_heading",
            3,
            SetHeadingLevelPayload(
                edit_type=EditType.SET_HEADING_LEVEL,
                block_id="blk_s22_heading",
                old_level=4,
                new_level=3,
            ),
            ["blk_s22_heading"],
            [],
            ["frag_s22_heading"],
            EvidenceAnchor(
                evidence_id="ev_fix_section_2_2_heading",
                block_ids=["blk_s22_heading"],
                source_fragment_ids=["frag_s22_heading"],
                excerpt="#### 2.2 Service Credits",
                rationale="The numbered subsection is one level below section 2.",
            ),
        ),
        make_operation(
            "op_merge_split_paragraph",
            4,
            MergeBlocksPayload(
                edit_type=EditType.MERGE_BLOCKS,
                block_ids=["blk_s2_notice_p1", "blk_s2_notice_p2"],
                retained_block_id="blk_s2_notice_p1",
                new_markdown=NOTICE_MERGED,
                source_fragment_ids=["frag_s2_notice_p1", "frag_s2_notice_p2"],
                content_fingerprint_before=before_merge,
                content_fingerprint_after=after_merge,
            ),
            ["blk_s2_notice_p1", "blk_s2_notice_p2"],
            [],
            ["frag_s2_notice_p1", "frag_s2_notice_p2"],
            EvidenceAnchor(
                evidence_id="ev_merge_split_paragraph",
                block_ids=["blk_s2_notice_p1", "blk_s2_notice_p2"],
                source_fragment_ids=["frag_s2_notice_p1", "frag_s2_notice_p2"],
                excerpt=f"{NOTICE_PART_1} | {NOTICE_PART_2}",
                rationale=(
                    "The first block ends without punctuation and the next page completes the "
                    "same sentence."
                ),
            ),
        ),
        make_operation(
            "op_repair_image_reference",
            5,
            UpdateImageReferencePayload(
                edit_type=EditType.UPDATE_IMAGE_REFERENCE,
                block_id="blk_image",
                old_uri="images/missing-annex-a.png",
                new_uri="assets/annex-a.png",
                new_asset_id="asset_annex_a",
                alt_text="Annex A reference architecture",
            ),
            ["blk_image"],
            [],
            ["frag_image"],
            EvidenceAnchor(
                evidence_id="ev_repair_image_reference",
                block_ids=["blk_image"],
                source_fragment_ids=["frag_image"],
                excerpt=IMAGE_RAW_MARKDOWN,
                rationale="The fixture's embedded asset hash resolves the damaged extraction URI.",
            ),
        ),
    ]


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def write_json(path: Path, value: Any) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def generate_fixture(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    asset_path = destination / "assets" / "annex-a.png"
    build_asset(asset_path)

    pdf_path = destination / "source.pdf"
    render_pdf(pdf_path, asset_path)
    pdf_sha = sha256_bytes(pdf_path.read_bytes())
    asset_sha = sha256_bytes(asset_path.read_bytes())

    write_text(destination / "raw.md", RAW_MARKDOWN)
    write_text(destination / "expected.md", EXPECTED_MARKDOWN)

    asset = AssetReference(
        asset_id="asset_annex_a",
        uri="assets/annex-a.png",
        media_type="image/png",
        sha256=asset_sha,
        width_px=576,
        height_px=300,
        alt_text="Annex A reference architecture",
        resolved=True,
    )
    findings = build_findings()
    operations = build_operations()
    operation_ids = [operation.operation_id for operation in operations]
    document = build_document(pdf_sha)
    raw_revision = build_raw_revision(findings)
    corrected_revision = build_corrected_revision(asset, operation_ids)

    raw_snapshot = DocumentSnapshot(document=document, revision=raw_revision)
    corrected_snapshot = DocumentSnapshot(document=document, revision=corrected_revision)
    proposal = CorrectionProposal(
        proposal_id="proposal_synthetic_v1",
        document_id=DOCUMENT_ID,
        base_revision_id=RAW_REVISION_ID,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        prompt_sha256=sha256_bytes(PROMPT_PATH.read_bytes()),
        operations=operations,
        created_at=PROPOSAL_CREATED_AT,
    )

    write_json(destination / "raw.mapping.json", raw_snapshot.model_dump(mode="json"))
    write_json(destination / "expected.mapping.json", corrected_snapshot.model_dump(mode="json"))
    write_json(destination / "expected.operations.json", proposal.model_dump(mode="json"))
    write_json(
        destination / "expected.findings.json",
        [finding.model_dump(mode="json") for finding in findings],
    )
    write_text(destination / "README.md", FIXTURE_README)

    generated_paths = [
        Path("assets/annex-a.png"),
        Path("expected.findings.json"),
        Path("expected.mapping.json"),
        Path("expected.md"),
        Path("expected.operations.json"),
        Path("manifest.json"),
        Path("raw.mapping.json"),
        Path("raw.md"),
        Path("README.md"),
        Path("source.pdf"),
    ]
    files: dict[str, dict[str, Any]] = {}
    for relative in generated_paths:
        if relative.name == "manifest.json":
            continue
        path = destination / relative
        content = path.read_bytes()
        files[str(relative).replace("\\", "/")] = {
            "sha256": sha256_bytes(content),
            "size": len(content),
        }
    manifest = {
        "fixture_id": FIXTURE_ID,
        "schema_version": "1.0.0",
        "expectation_origin": "manually_specified_fixture_data",
        "synthetic": True,
        "source_spec": "tools/fixture_content.py",
        "source_spec_sha256": sha256_bytes((ROOT / "tools" / "fixture_content.py").read_bytes()),
        "generator": "tools/generate_fixture.py",
        "generated_at": CREATED_AT,
        "page_count": 2,
        "page_frame": {
            "width_pt": PAGE_WIDTH,
            "height_pt": PAGE_HEIGHT,
            "origin": "top_left",
            "unit": "pt",
        },
        "files": files,
    }
    write_json(destination / "manifest.json", manifest)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=FIXTURE_DIR)
    args = parser.parse_args()
    if args.check:
        with tempfile.TemporaryDirectory(prefix="correction-fixture-") as temporary:
            generated = Path(temporary)
            generate_fixture(generated)
            stale = [
                path.relative_to(generated).as_posix()
                for path in sorted(generated.rglob("*"))
                if path.is_file()
                and (
                    not (args.output_dir / path.relative_to(generated)).is_file()
                    or path.read_bytes()
                    != (args.output_dir / path.relative_to(generated)).read_bytes()
                )
            ]
        if stale:
            print("Fixture regeneration differs:", ", ".join(stale))
            return 1
        print("Fixture regeneration is byte-for-byte reproducible.")
        return 0
    generate_fixture(args.output_dir)
    print(f"Generated synthetic fixture at {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
