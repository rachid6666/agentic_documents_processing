"""Offline reference and preservation checks for a revision-bound proposal."""

from __future__ import annotations

import hashlib

from agentic_doc_correction.contracts import (
    CorrectionProposal,
    DocumentRevision,
    MergeBlocksPayload,
    ReplaceMarkdownPayload,
    SetHeadingLevelPayload,
    SplitBlockPayload,
    UpdateImageReferencePayload,
)


def content_fingerprint(text: str) -> str:
    """Whitespace-normalized text hash used for safe paragraph joins and splits."""
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def validate_proposal_against_revision(
    proposal: CorrectionProposal, revision: DocumentRevision
) -> None:
    """Check references against the immutable base without applying any edits.

    This foundation checks paragraph join/split content and formatting replacements
    conservatively. Broader Markdown formatting normalization belongs with the
    deterministic application milestone and its evaluated parser.
    """
    if (proposal.document_id, proposal.base_revision_id) != (
        revision.document_id,
        revision.revision_id,
    ):
        raise ValueError("proposal document and base revision must match the supplied revision")
    blocks = {block.block_id: block for block in revision.blocks}
    sections = {section.section_id for section in revision.sections}
    fragments = {
        fragment.fragment_id for block in revision.blocks for fragment in block.source_fragments
    }
    for operation in proposal.operations:
        preconditions = operation.preconditions
        if preconditions.expected_content_sha256 != revision.content_sha256:
            raise ValueError("operation targets a stale revision content hash")
        if not set(preconditions.required_block_ids) <= blocks.keys():
            raise ValueError("operation references an unknown block")
        if not set(preconditions.required_section_ids) <= sections:
            raise ValueError("operation references an unknown section")
        if not set(preconditions.required_source_fragment_ids) <= fragments:
            raise ValueError("operation references an unknown source fragment")

        payload = operation.payload
        if isinstance(payload, (MergeBlocksPayload, SplitBlockPayload, ReplaceMarkdownPayload)):
            block_ids = (
                payload.block_ids if isinstance(payload, MergeBlocksPayload) else [payload.block_id]
            )
            source_fragments = {
                fragment.fragment_id
                for block_id in block_ids
                for fragment in blocks[block_id].source_fragments
            }
            if source_fragments != set(preconditions.required_source_fragment_ids):
                raise ValueError("content operation must retain every contributing source fragment")
            before = " ".join(blocks[block_id].markdown for block_id in block_ids)
            after = (
                " ".join(part.markdown for part in payload.parts)
                if isinstance(payload, SplitBlockPayload)
                else payload.new_markdown
            )
            expected_before = content_fingerprint(before)
            if (
                expected_before != payload.content_fingerprint_before
                or content_fingerprint(after) != payload.content_fingerprint_after
                or content_fingerprint(after) != expected_before
            ):
                raise ValueError("operation would change source wording or supplied fingerprints")
        if isinstance(payload, MergeBlocksPayload):
            orders = [blocks[block_id].order_index for block_id in payload.block_ids]
            if orders != sorted(orders):
                raise ValueError("paragraph merge inputs must follow source reading order")
        if (
            isinstance(payload, SetHeadingLevelPayload)
            and blocks[payload.block_id].heading_level != payload.old_level
        ):
            raise ValueError("heading-level precondition does not match the source heading")
        if isinstance(payload, UpdateImageReferencePayload):
            image = blocks[payload.block_id].image
            if image is None or image.uri != payload.old_uri:
                raise ValueError("image-reference precondition does not match the source image")
