"""Document, revision, block, section, and source-mapping contracts."""

from __future__ import annotations

import hashlib
from typing import Any, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from agentic_doc_correction.contracts.common import (
    SCHEMA_VERSION,
    BlockType,
    CoordinateConvention,
    DocumentRevisionStatus,
    FindingCategory,
    FindingStatus,
    Identifier,
    MappingPrecision,
    NonEmptyText,
    NumberingBasis,
    PageRotation,
    ProviderName,
    SchemaVersion,
    Severity,
    Sha256,
    StrictModel,
)


class BoundingBox(StrictModel):
    """Axis-aligned box in canonical PDF points with a top-left origin."""

    x0: float = Field(ge=0)
    y0: float = Field(ge=0)
    x1: float = Field(gt=0)
    y1: float = Field(gt=0)

    @model_validator(mode="after")
    def positive_area(self) -> Self:
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("bounding box must have positive width and height")
        return self


class PageFrame(StrictModel):
    """Unrotated CropBox dimensions and display rotation for one PDF page."""

    width_pt: float = Field(gt=0)
    height_pt: float = Field(gt=0)
    crop_origin_x_pt: float = 0
    crop_origin_y_pt: float = 0
    pdf_user_unit: float = Field(default=1, gt=0)
    rotation_degrees: PageRotation = 0
    origin: Literal["top_left"] = "top_left"
    unit: Literal["pt"] = "pt"


class OriginalCoordinates(StrictModel):
    """Optional raw extractor coordinates retained for debugging and alignment."""

    provider: NonEmptyText
    coordinate_system: NonEmptyText
    unit: NonEmptyText
    raw_bbox: list[float] = Field(min_length=4, max_length=4)
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class SourceFragment(StrictModel):
    fragment_id: Identifier
    document_id: Identifier
    page_index: int = Field(ge=0)
    printed_page_label: str | None = None
    page_frame: PageFrame
    bbox: BoundingBox | None = None
    mapping_precision: MappingPrecision
    unresolved_reason: str | None = None
    source_block_id: Identifier | None = None
    text_excerpt: str | None = None
    original_coordinates: OriginalCoordinates | None = None
    alignment_method: str | None = None
    original_text_start: int | None = Field(default=None, ge=0)
    original_text_end: int | None = Field(default=None, ge=0)
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_location(self) -> Self:
        if (
            self.mapping_precision in {MappingPrecision.EXACT, MappingPrecision.APPROXIMATE}
            and self.bbox is None
        ):
            raise ValueError("exact and approximate mappings require a bounding box")
        if self.mapping_precision is MappingPrecision.UNRESOLVED and not self.unresolved_reason:
            raise ValueError("unresolved mappings require unresolved_reason")
        if (
            self.mapping_precision
            in {
                MappingPrecision.UNRESOLVED,
                MappingPrecision.SECTION_ONLY,
                MappingPrecision.PAGE_ONLY,
            }
            and self.bbox is not None
        ):
            raise ValueError("unresolved, page-only, and section-only mappings cannot claim a box")
        if self.bbox is not None and (
            self.bbox.x1 > self.page_frame.width_pt or self.bbox.y1 > self.page_frame.height_pt
        ):
            raise ValueError("bounding box must fit inside the unrotated page frame")
        return self


class AssetReference(StrictModel):
    asset_id: Identifier
    uri: NonEmptyText
    media_type: str | None = None
    sha256: Sha256 | None = None
    width_px: int | None = Field(default=None, gt=0)
    height_px: int | None = Field(default=None, gt=0)
    alt_text: str | None = None
    resolved: bool = True

    @model_validator(mode="after")
    def resolved_asset_has_content_identity(self) -> Self:
        if self.resolved and not self.sha256:
            raise ValueError("resolved image assets require sha256")
        return self


class DocumentBlock(StrictModel):
    block_id: Identifier
    document_id: Identifier
    revision_id: Identifier
    order_index: int = Field(ge=0)
    block_type: BlockType
    markdown: str
    original_markdown: str | None = None
    raw_line_start: int | None = Field(default=None, ge=1)
    raw_line_end: int | None = Field(default=None, ge=1)
    heading_level: int | None = Field(default=None, ge=1, le=6)
    source_fragments: list[SourceFragment] = Field(default_factory=list)
    mapping_precision: MappingPrecision
    unresolved_reason: str | None = None
    content_sha256: Sha256
    image: AssetReference | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_block(self) -> Self:
        if self.block_type is BlockType.HEADING:
            if self.heading_level is None:
                raise ValueError("heading blocks require heading_level")
        elif self.heading_level is not None:
            raise ValueError("heading_level is only valid for heading blocks")

        if self.block_type is BlockType.IMAGE and self.image is None:
            raise ValueError("image blocks require an image reference")
        if self.block_type is not BlockType.IMAGE and self.image is not None:
            raise ValueError("image references are only valid on image blocks")

        fragment_ids = [fragment.fragment_id for fragment in self.source_fragments]
        if len(fragment_ids) != len(set(fragment_ids)):
            raise ValueError("source fragment IDs must be unique within a block")
        if any(fragment.document_id != self.document_id for fragment in self.source_fragments):
            raise ValueError("source fragments must belong to the owning document")
        if not self.source_fragments and self.mapping_precision is not MappingPrecision.UNRESOLVED:
            raise ValueError("blocks without source fragments must be marked unresolved")
        if self.mapping_precision is MappingPrecision.UNRESOLVED and not self.unresolved_reason:
            raise ValueError("unresolved block mappings require unresolved_reason")
        if self.mapping_precision is MappingPrecision.EXACT and any(
            fragment.mapping_precision is not MappingPrecision.EXACT
            for fragment in self.source_fragments
        ):
            raise ValueError("exact blocks require exact source fragments")
        if hashlib.sha256(self.markdown.encode("utf-8")).hexdigest() != self.content_sha256:
            raise ValueError("block content_sha256 must match its exact Markdown bytes")
        return self


class Section(StrictModel):
    section_id: Identifier
    document_id: Identifier
    revision_id: Identifier
    title: NonEmptyText
    level: int = Field(ge=1, le=6)
    parent_section_id: Identifier | None = None
    order_index: int = Field(ge=0)
    block_ids: list[Identifier] = Field(min_length=1)
    heading_block_id: Identifier
    numbering_label: str | None = None
    original_number: str | None = None
    child_section_ids: list[Identifier] = Field(default_factory=list)
    source_page_start: int | None = Field(default=None, ge=0)
    source_page_end: int | None = Field(default=None, ge=0)
    numbering_basis: NumberingBasis = NumberingBasis.NOT_APPLICABLE
    mapping_precision: MappingPrecision
    unresolved_reason: str | None = None

    @model_validator(mode="after")
    def validate_section(self) -> Self:
        if len(self.block_ids) != len(set(self.block_ids)):
            raise ValueError("section block membership must be unique")
        if self.heading_block_id not in self.block_ids:
            raise ValueError("heading_block_id must be included in block_ids")
        if self.parent_section_id == self.section_id:
            raise ValueError("a section cannot be its own parent")
        if self.mapping_precision is MappingPrecision.UNRESOLVED and not self.unresolved_reason:
            raise ValueError("unresolved section mappings require unresolved_reason")
        return self


class EvidenceAnchor(StrictModel):
    evidence_id: Identifier
    block_ids: list[Identifier] = Field(default_factory=list)
    section_ids: list[Identifier] = Field(default_factory=list)
    source_fragment_ids: list[Identifier] = Field(default_factory=list)
    excerpt: str | None = None
    rationale: NonEmptyText

    @model_validator(mode="after")
    def has_anchor(self) -> Self:
        anchors = self.block_ids + self.section_ids + self.source_fragment_ids
        if not anchors:
            raise ValueError(
                "evidence must reference at least one block, section, or source fragment"
            )
        if len(anchors) != len(set(anchors)):
            raise ValueError("evidence identifiers must be unique within an anchor")
        return self


class ValidationFinding(StrictModel):
    finding_id: Identifier
    document_id: Identifier
    revision_id: Identifier
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,79}$")
    category: FindingCategory
    severity: Severity
    status: FindingStatus
    message: NonEmptyText
    evidence: list[EvidenceAnchor] = Field(min_length=1)
    validator_version: NonEmptyText
    created_at: AwareDatetime
    resolution: str | None = None

    @model_validator(mode="after")
    def resolved_findings_have_resolution(self) -> Self:
        evidence_ids = [item.evidence_id for item in self.evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("finding evidence IDs must be unique")
        if (
            self.status in {FindingStatus.RESOLVED, FindingStatus.ACCEPTED_RISK}
            and not self.resolution
        ):
            raise ValueError("resolved or accepted findings require a resolution note")
        return self


class ProcessingSnapshot(StrictModel):
    pipeline_version: NonEmptyText
    config_version: NonEmptyText
    provider: ProviderName
    model_id: NonEmptyText
    model_profile_id: Identifier
    data_classification: Literal["public", "internal", "confidential"]
    data_residency: Literal["local", "eu", "public_only", "unspecified"]
    prompt_id: Identifier | None = None
    prompt_version: str | None = None
    prompt_sha256: Sha256 | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    source_mapping_version: NonEmptyText
    created_with: NonEmptyText

    @model_validator(mode="after")
    def prompt_identity_is_complete(self) -> Self:
        values = (self.prompt_id, self.prompt_version, self.prompt_sha256)
        if any(value is not None for value in values) and not all(
            value is not None for value in values
        ):
            raise ValueError(
                "prompt_id, prompt_version, and prompt_sha256 must be supplied together"
            )
        return self


class Document(StrictModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    document_id: Identifier
    title: NonEmptyText
    original_pdf_uri: NonEmptyText
    original_pdf_sha256: Sha256
    created_at: AwareDatetime
    current_revision_id: Identifier | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentRevision(StrictModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    revision_id: Identifier
    document_id: Identifier
    revision_number: int = Field(ge=1)
    parent_revision_id: Identifier | None = None
    status: DocumentRevisionStatus
    artifact_uri: NonEmptyText
    content_sha256: Sha256
    created_at: AwareDatetime
    source_mapping_version: NonEmptyText
    coordinate_convention: CoordinateConvention = "pdf_top_left_v1"
    blocks: list[DocumentBlock] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    assets: list[AssetReference] = Field(default_factory=list)
    validation_findings: list[ValidationFinding] = Field(default_factory=list)
    applied_operation_ids: list[Identifier] = Field(default_factory=list)
    model_call_ids: list[Identifier] = Field(default_factory=list)
    processing: ProcessingSnapshot
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_revision_graph(self) -> Self:
        if self.parent_revision_id == self.revision_id:
            raise ValueError("a revision cannot be its own parent")
        if (self.revision_number == 1) != (self.parent_revision_id is None):
            raise ValueError(
                "the initial revision has no parent and later revisions require a parent"
            )
        if self.source_mapping_version != self.processing.source_mapping_version:
            raise ValueError("revision and processing source-mapping versions must match")
        self._validate_unique_ids()
        self._validate_owned_records()
        self._validate_block_order()
        self._validate_sections()
        self._validate_findings(self._source_fragment_ids())
        self._validate_assets()
        if len(self.applied_operation_ids) != len(set(self.applied_operation_ids)):
            raise ValueError("applied_operation_ids must be unique")
        if len(self.model_call_ids) != len(set(self.model_call_ids)):
            raise ValueError("model_call_ids must be unique")
        return self

    def _validate_unique_ids(self) -> None:
        for label, values in (
            ("block", [block.block_id for block in self.blocks]),
            ("section", [section.section_id for section in self.sections]),
            ("asset", [asset.asset_id for asset in self.assets]),
            ("finding", [finding.finding_id for finding in self.validation_findings]),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{label} IDs must be unique within a revision")

    def _validate_owned_records(self) -> None:
        for block in self.blocks:
            if block.document_id != self.document_id or block.revision_id != self.revision_id:
                raise ValueError("all blocks must belong to the revision and document")
        for section in self.sections:
            if section.document_id != self.document_id or section.revision_id != self.revision_id:
                raise ValueError("all sections must belong to the revision and document")
        for finding in self.validation_findings:
            if finding.document_id != self.document_id or finding.revision_id != self.revision_id:
                raise ValueError("all findings must belong to the revision and document")

    def _validate_block_order(self) -> None:
        order = sorted(block.order_index for block in self.blocks)
        if order != list(range(len(self.blocks))):
            raise ValueError("block order_index values must be contiguous from zero")

    def _validate_sections(self) -> None:
        block_ids = {block.block_id for block in self.blocks}
        section_ids = {section.section_id for section in self.sections}
        assigned_blocks: set[str] = set()
        parent_by_section: dict[str, str | None] = {}
        blocks_by_id = {block.block_id: block for block in self.blocks}
        sections_by_id = {section.section_id: section for section in self.sections}

        for section in self.sections:
            missing_blocks = set(section.block_ids) - block_ids
            if missing_blocks:
                raise ValueError(
                    f"section {section.section_id} references unknown blocks: "
                    f"{sorted(missing_blocks)}"
                )
            overlap = assigned_blocks.intersection(section.block_ids)
            if overlap:
                raise ValueError(f"blocks cannot belong to multiple sections: {sorted(overlap)}")
            assigned_blocks.update(section.block_ids)

            heading = blocks_by_id[section.heading_block_id]
            if heading.block_type is not BlockType.HEADING:
                raise ValueError("section heading_block_id must reference a heading block")
            if section.level != heading.heading_level:
                raise ValueError("section level must match its heading block")
            block_order = [blocks_by_id[block_id].order_index for block_id in section.block_ids]
            if block_order != sorted(block_order):
                raise ValueError("section block_ids must follow persisted block order")
            if section.block_ids[0] != section.heading_block_id:
                raise ValueError("the first section member must be its heading block")

            if section.parent_section_id is not None:
                if section.parent_section_id not in section_ids:
                    raise ValueError("section parent must exist in the same revision")
                if sections_by_id[section.parent_section_id].level >= section.level:
                    raise ValueError("section parent must have a shallower heading level")
                parent_by_section[section.section_id] = section.parent_section_id
            else:
                parent_by_section[section.section_id] = None

        sibling_orders: dict[str | None, list[int]] = {}
        for section in self.sections:
            sibling_orders.setdefault(section.parent_section_id, []).append(section.order_index)
        for orders in sibling_orders.values():
            if len(orders) != len(set(orders)):
                raise ValueError("section order_index values must be unique among siblings")

        for section_id in parent_by_section:
            seen: set[str] = set()
            cursor: str | None = section_id
            while cursor is not None:
                if cursor in seen:
                    raise ValueError("section parent relationships must not contain a cycle")
                seen.add(cursor)
                cursor = parent_by_section.get(cursor)

    def _source_fragment_ids(self) -> set[str]:
        fragments: dict[str, SourceFragment] = {}
        frames: dict[int, PageFrame] = {}
        for block in self.blocks:
            for fragment in block.source_fragments:
                previous = fragments.get(fragment.fragment_id)
                if previous is not None and previous != fragment:
                    raise ValueError("a fragment ID cannot refer to conflicting source locations")
                fragments[fragment.fragment_id] = fragment
                previous_frame = frames.get(fragment.page_index)
                if previous_frame is not None and previous_frame != fragment.page_frame:
                    raise ValueError("all fragments on a page must share its page frame")
                frames[fragment.page_index] = fragment.page_frame
        return set(fragments)

    def _validate_findings(self, fragment_ids: set[str]) -> None:
        block_ids = {block.block_id for block in self.blocks}
        section_ids = {section.section_id for section in self.sections}
        for finding in self.validation_findings:
            for evidence in finding.evidence:
                if not set(evidence.block_ids) <= block_ids:
                    raise ValueError("finding evidence references an unknown block")
                if not set(evidence.section_ids) <= section_ids:
                    raise ValueError("finding evidence references an unknown section")
                if not set(evidence.source_fragment_ids) <= fragment_ids:
                    raise ValueError("finding evidence references an unknown source fragment")

    def _validate_assets(self) -> None:
        asset_ids = {asset.asset_id for asset in self.assets}
        for asset in self.assets:
            if not asset.resolved:
                raise ValueError("revision asset registry may contain only resolved assets")
        for block in self.blocks:
            if (
                block.image is not None
                and block.image.resolved
                and block.image.asset_id not in asset_ids
            ):
                raise ValueError("resolved image references must be registered in revision assets")
            if block.image is not None and block.image.resolved:
                registered = next(
                    asset for asset in self.assets if asset.asset_id == block.image.asset_id
                )
                if registered != block.image:
                    raise ValueError("image references must agree with registered asset metadata")


class DocumentSnapshot(StrictModel):
    document: Document
    revision: DocumentRevision

    @model_validator(mode="after")
    def owners_match(self) -> Self:
        if self.document.document_id != self.revision.document_id:
            raise ValueError("snapshot document and revision must share document_id")
        return self
