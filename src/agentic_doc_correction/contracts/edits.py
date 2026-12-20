"""Structured, evidence-backed edit proposals and correction proposals."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from agentic_doc_correction.contracts.common import (
    SCHEMA_VERSION,
    EditStatus,
    EditType,
    Identifier,
    NonEmptyText,
    SchemaVersion,
    Sha256,
    StrictModel,
)
from agentic_doc_correction.contracts.document import EvidenceAnchor


class OperationPreconditions(StrictModel):
    expected_content_sha256: Sha256
    required_block_ids: list[Identifier] = Field(default_factory=list)
    required_section_ids: list[Identifier] = Field(default_factory=list)
    required_source_fragment_ids: list[Identifier] = Field(default_factory=list)

    @model_validator(mode="after")
    def identifiers_are_unique(self) -> Self:
        for values in (
            self.required_block_ids,
            self.required_section_ids,
            self.required_source_fragment_ids,
        ):
            if len(values) != len(set(values)):
                raise ValueError("precondition identifiers must be unique")
        return self


class OperationAudit(StrictModel):
    actor: NonEmptyText
    rationale: NonEmptyText
    created_at: AwareDatetime
    evidence_ids: list[Identifier] = Field(min_length=1)

    @model_validator(mode="after")
    def evidence_ids_are_unique(self) -> Self:
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("audit evidence_ids must be unique")
        return self


class SetHeadingLevelPayload(StrictModel):
    edit_type: Literal[EditType.SET_HEADING_LEVEL]
    block_id: Identifier
    old_level: int | None = Field(default=None, ge=1, le=6)
    new_level: int = Field(ge=1, le=6)

    @model_validator(mode="after")
    def level_changes(self) -> Self:
        if self.old_level == self.new_level:
            raise ValueError("heading level edit must change the level")
        return self


class MergeBlocksPayload(StrictModel):
    edit_type: Literal[EditType.MERGE_BLOCKS]
    block_ids: list[Identifier] = Field(min_length=2)
    retained_block_id: Identifier
    new_markdown: NonEmptyText
    source_fragment_ids: list[Identifier] = Field(min_length=1)
    content_fingerprint_before: Sha256
    content_fingerprint_after: Sha256

    @model_validator(mode="after")
    def merge_is_content_preserving(self) -> Self:
        if len(self.block_ids) != len(set(self.block_ids)):
            raise ValueError("merged block IDs must be unique")
        if self.retained_block_id not in self.block_ids:
            raise ValueError("retained_block_id must be one of the merged block IDs")
        if len(self.source_fragment_ids) != len(set(self.source_fragment_ids)):
            raise ValueError("merged source fragment IDs must be unique")
        if self.content_fingerprint_before != self.content_fingerprint_after:
            raise ValueError("merge operations must preserve the normalized content fingerprint")
        return self


class BlockPart(StrictModel):
    block_id: Identifier
    markdown: NonEmptyText
    source_fragment_ids: list[Identifier] = Field(min_length=1)

    @model_validator(mode="after")
    def source_ids_are_unique(self) -> Self:
        if len(self.source_fragment_ids) != len(set(self.source_fragment_ids)):
            raise ValueError("part source fragment IDs must be unique")
        return self


class SplitBlockPayload(StrictModel):
    edit_type: Literal[EditType.SPLIT_BLOCK]
    block_id: Identifier
    parts: list[BlockPart] = Field(min_length=2)
    content_fingerprint_before: Sha256
    content_fingerprint_after: Sha256

    @model_validator(mode="after")
    def split_is_content_preserving(self) -> Self:
        part_ids = [part.block_id for part in self.parts]
        if len(part_ids) != len(set(part_ids)):
            raise ValueError("split result block IDs must be unique")
        if self.content_fingerprint_before != self.content_fingerprint_after:
            raise ValueError("split operations must preserve the normalized content fingerprint")
        return self


class RemovePageFurniturePayload(StrictModel):
    edit_type: Literal[EditType.REMOVE_PAGE_FURNITURE]
    block_ids: list[Identifier] = Field(min_length=1)
    reason_code: Literal["header", "footer", "mixed_page_furniture"] = "mixed_page_furniture"

    @model_validator(mode="after")
    def block_ids_are_unique(self) -> Self:
        if len(self.block_ids) != len(set(self.block_ids)):
            raise ValueError("page furniture block IDs must be unique")
        return self


class MoveSectionPayload(StrictModel):
    edit_type: Literal[EditType.MOVE_SECTION]
    section_id: Identifier
    old_parent_section_id: Identifier | None
    new_parent_section_id: Identifier | None
    old_order_index: int = Field(ge=0)
    new_order_index: int = Field(ge=0)

    @model_validator(mode="after")
    def move_changes_position(self) -> Self:
        unchanged_parent = self.old_parent_section_id == self.new_parent_section_id
        if unchanged_parent and self.old_order_index == self.new_order_index:
            raise ValueError("move operation must change parent or order")
        return self


class RenumberSectionPayload(StrictModel):
    edit_type: Literal[EditType.RENUMBER_SECTION]
    section_id: Identifier
    old_label: NonEmptyText
    new_label: NonEmptyText
    rationale: NonEmptyText

    @model_validator(mode="after")
    def number_changes(self) -> Self:
        if self.old_label == self.new_label:
            raise ValueError("renumber operation must change the section label")
        return self


class UpdateImageReferencePayload(StrictModel):
    edit_type: Literal[EditType.UPDATE_IMAGE_REFERENCE]
    block_id: Identifier
    old_uri: NonEmptyText
    new_uri: NonEmptyText
    new_asset_id: Identifier | None = None
    alt_text: str | None = None

    @model_validator(mode="after")
    def reference_changes(self) -> Self:
        if self.old_uri == self.new_uri and self.new_asset_id is None:
            raise ValueError(
                "image reference edit must change the URI or provide an asset identity"
            )
        return self


class ReplaceMarkdownPayload(StrictModel):
    edit_type: Literal[EditType.REPLACE_MARKDOWN]
    block_id: Identifier
    new_markdown: NonEmptyText
    source_fragment_ids: list[Identifier] = Field(min_length=1)
    content_fingerprint_before: Sha256
    content_fingerprint_after: Sha256

    @model_validator(mode="after")
    def replace_is_content_preserving(self) -> Self:
        if self.content_fingerprint_before != self.content_fingerprint_after:
            raise ValueError(
                "markdown replacement may change formatting only, not normalized content"
            )
        if len(self.source_fragment_ids) != len(set(self.source_fragment_ids)):
            raise ValueError("source fragment IDs must be unique")
        return self


class NormalizeListPayload(StrictModel):
    edit_type: Literal[EditType.NORMALIZE_LIST]
    block_id: Identifier
    marker: Literal["-"] = "-"


class AssociateSectionNumberPayload(StrictModel):
    edit_type: Literal[EditType.ASSOCIATE_SECTION_NUMBER]
    number_block_id: Identifier
    heading_block_id: Identifier


class MoveImagePayload(StrictModel):
    edit_type: Literal[EditType.MOVE_IMAGE]
    block_id: Identifier
    anchor_block_id: Identifier
    position: Literal["before", "after"]


EditPayload = Annotated[
    SetHeadingLevelPayload
    | MergeBlocksPayload
    | SplitBlockPayload
    | RemovePageFurniturePayload
    | MoveSectionPayload
    | RenumberSectionPayload
    | UpdateImageReferencePayload
    | ReplaceMarkdownPayload
    | NormalizeListPayload
    | AssociateSectionNumberPayload
    | MoveImagePayload,
    Field(discriminator="edit_type"),
]


class EditOperation(StrictModel):
    operation_version: SchemaVersion = SCHEMA_VERSION
    operation_id: Identifier
    proposed_operation_id: str | None = None
    document_id: Identifier
    base_revision_id: Identifier
    result_revision_id: Identifier | None = None
    sequence: int = Field(ge=0)
    edit_type: EditType
    payload: EditPayload
    preconditions: OperationPreconditions
    evidence: list[EvidenceAnchor] = Field(min_length=1)
    audit: OperationAudit | None = None
    status: EditStatus = EditStatus.PROPOSED
    idempotency_key: Sha256 | None = None
    created_at: AwareDatetime

    @model_validator(mode="after")
    def validate_operation(self) -> Self:
        if self.payload.edit_type is not self.edit_type:
            raise ValueError("edit_type must match payload.edit_type")

        payload_block_ids, payload_section_ids = self._payload_references()
        if not payload_block_ids <= set(self.preconditions.required_block_ids):
            raise ValueError("payload block references must be included in preconditions")
        if not payload_section_ids <= set(self.preconditions.required_section_ids):
            raise ValueError("payload section references must be included in preconditions")
        for evidence in self.evidence:
            if not set(evidence.block_ids) <= set(self.preconditions.required_block_ids):
                raise ValueError("evidence block IDs must be declared in preconditions")
            if not set(evidence.section_ids) <= set(self.preconditions.required_section_ids):
                raise ValueError("evidence section IDs must be declared in preconditions")
            if not set(evidence.source_fragment_ids) <= set(
                self.preconditions.required_source_fragment_ids
            ):
                raise ValueError("evidence fragment IDs must be declared in preconditions")
        if isinstance(self.payload, (MergeBlocksPayload, ReplaceMarkdownPayload)) and set(
            self.payload.source_fragment_ids
        ) != set(self.preconditions.required_source_fragment_ids):
            raise ValueError("content edits must preserve all declared source fragments")
        if isinstance(self.payload, SplitBlockPayload):
            retained_fragments = {
                fragment_id
                for part in self.payload.parts
                for fragment_id in part.source_fragment_ids
            }
            if retained_fragments != set(self.preconditions.required_source_fragment_ids):
                raise ValueError("split parts must preserve all declared source fragments")

        evidence_ids = [evidence.evidence_id for evidence in self.evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("operation evidence IDs must be unique")

        if self.edit_type is EditType.RENUMBER_SECTION:
            if self.audit is None:
                raise ValueError("numbering changes require an audit record")
            if not self.preconditions.required_source_fragment_ids:
                raise ValueError("numbering changes require source fragment evidence")
            if not any(evidence.source_fragment_ids for evidence in self.evidence):
                raise ValueError("numbering audit must cite source fragment evidence")
        if self.audit is not None and not set(self.audit.evidence_ids) <= set(evidence_ids):
            raise ValueError("audit evidence_ids must reference operation evidence")

        if self.status is EditStatus.APPLIED:
            if self.result_revision_id is None:
                raise ValueError("applied operations require result_revision_id")
            if self.result_revision_id == self.base_revision_id:
                raise ValueError("applied operation must produce a new revision")
        elif self.result_revision_id == self.base_revision_id:
            raise ValueError("result_revision_id cannot equal base_revision_id")
        return self

    def _payload_references(self) -> tuple[set[str], set[str]]:
        payload = self.payload
        if isinstance(payload, NormalizeListPayload):
            return {payload.block_id}, set()
        if isinstance(payload, AssociateSectionNumberPayload):
            return {payload.number_block_id, payload.heading_block_id}, set()
        if isinstance(payload, MoveImagePayload):
            return {payload.block_id, payload.anchor_block_id}, set()
        if isinstance(
            payload,
            (SetHeadingLevelPayload, UpdateImageReferencePayload, ReplaceMarkdownPayload),
        ):
            return {payload.block_id}, set()
        if isinstance(payload, (MergeBlocksPayload, RemovePageFurniturePayload)):
            return set(payload.block_ids), set()
        if isinstance(payload, SplitBlockPayload):
            return {payload.block_id}, set()
        if isinstance(payload, (MoveSectionPayload, RenumberSectionPayload)):
            section_ids = {payload.section_id}
            if isinstance(payload, MoveSectionPayload):
                section_ids.update(
                    parent
                    for parent in (payload.old_parent_section_id, payload.new_parent_section_id)
                    if parent is not None
                )
            return set(), section_ids
        raise TypeError(f"unsupported payload type: {type(payload).__name__}")


class CorrectionProposal(StrictModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    proposal_id: Identifier
    document_id: Identifier
    base_revision_id: Identifier
    prompt_id: Identifier
    prompt_version: NonEmptyText
    prompt_sha256: Sha256
    model_call_ids: list[Identifier] = Field(default_factory=list)
    operations: list[EditOperation] = Field(default_factory=list)
    unresolved_issues: list[NonEmptyText] = Field(default_factory=list)
    created_at: AwareDatetime

    @model_validator(mode="after")
    def proposal_is_revision_bound(self) -> Self:
        operation_ids = [operation.operation_id for operation in self.operations]
        if len(operation_ids) != len(set(operation_ids)):
            raise ValueError("proposal operation IDs must be unique")
        sequences = [operation.sequence for operation in self.operations]
        if sequences != list(range(len(sequences))):
            raise ValueError("proposal operations must be ordered contiguously from zero")
        for operation in self.operations:
            if (
                operation.document_id != self.document_id
                or operation.base_revision_id != self.base_revision_id
            ):
                raise ValueError("all proposed operations must target the proposal revision")
        if len(self.model_call_ids) != len(set(self.model_call_ids)):
            raise ValueError("model_call_ids must be unique")
        return self
