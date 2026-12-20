"""Transactional edit preparation and deterministic content-preserving application."""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from typing import Any, Literal

from pydantic import Field

from agentic_doc_correction.contracts import (
    BlockType,
    CorrectionProposal,
    DocumentBlock,
    DocumentRevision,
    EditOperation,
    EditType,
    EvidenceAnchor,
    MergeBlocksPayload,
    OperationAudit,
    OperationPreconditions,
    RemovePageFurniturePayload,
    RenumberSectionPayload,
    SetHeadingLevelPayload,
    StrictModel,
    UpdateImageReferencePayload,
)
from agentic_doc_correction.contracts.edits import (
    AssociateSectionNumberPayload,
    MoveImagePayload,
    NormalizeListPayload,
)
from agentic_doc_correction.ingestion import NUMBER, derive_sections, digest, normalized
from agentic_doc_correction.persistence import identifier, now
from agentic_doc_correction.validation import (
    content_fingerprint,
    validate_proposal_against_revision,
)


class EditIntent(StrictModel):
    operation_id: str
    edit_type: Literal[
        "set_heading_level",
        "remove_page_furniture",
        "merge_blocks",
        "renumber_section",
        "update_image_reference",
        "normalize_list",
        "associate_section_number",
        "move_image",
    ]
    target_block_ids: list[str] = Field(min_length=1, max_length=12)
    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            'set_heading_level uses {"level": 1..6}. '
            'update_image_reference uses {"asset_id": "existing ID"}. '
            'renumber_section uses {"number": "source label"}. '
            'move_image uses {"position": "before" or "after"}. Other edits use {}.'
        ),
    )
    evidence_fragment_ids: list[str] = Field(default_factory=list, max_length=30)
    reason: str = Field(min_length=1, max_length=800)


class EvidenceRequest(StrictModel):
    tool: Literal["read_blocks", "read_neighbors", "read_page", "read_outline", "inspect_crop"]
    block_ids: list[str] = Field(default_factory=list, max_length=12)
    page_index: int | None = Field(default=None, ge=0)


class AgentReply(StrictModel):
    edits: list[EditIntent] = Field(default_factory=list, max_length=20)
    evidence_requests: list[EvidenceRequest] = Field(default_factory=list, max_length=4)
    unresolved_issues: list[str] = Field(default_factory=list, max_length=20)
    outline_notes: str = Field(default="", max_length=1000)


def proposed_heading_level(block: DocumentBlock) -> int | None:
    title = re.sub(r"^#+\s+", "", block.markdown)
    number = NUMBER.match(title)
    return min(6, number.group(1).count(".") + 2) if number else block.heading_level


def is_furniture(block: DocumentBlock, revision: DocumentRevision) -> bool:
    if not block.source_fragments:
        return False
    marginal = all(
        fragment.bbox is not None
        and (
            fragment.bbox.y1 < fragment.page_frame.height_pt * 0.12
            or fragment.bbox.y0 > fragment.page_frame.height_pt * 0.90
        )
        for fragment in block.source_fragments
    )
    repeats = [
        other
        for other in revision.blocks
        if normalized(other.markdown) == normalized(block.markdown)
    ]
    pages = {fragment.page_index for other in repeats for fragment in other.source_fragments}
    page_label = bool(re.search(r"\bpage\s+\d+\s+(?:of|/)\s+\d+\b", block.markdown, re.I))
    return marginal and (len(pages) > 1 or page_label)


def make_operation(
    intent: EditIntent, revision: DocumentRevision, sequence: int, active_ids: set[str]
) -> EditOperation:
    blocks = {block.block_id: block for block in revision.blocks}
    targets = intent.target_block_ids
    if not set(targets) <= active_ids or not set(targets) <= blocks.keys():
        raise ValueError("edit targets are outside the active document window")
    sources = {
        fragment.fragment_id for target in targets for fragment in blocks[target].source_fragments
    }
    if not set(intent.evidence_fragment_ids) <= sources or not intent.evidence_fragment_ids:
        raise ValueError("edit must cite source evidence from its target blocks")
    args = intent.arguments
    kind = intent.edit_type
    if (
        kind
        in {"set_heading_level", "renumber_section", "update_image_reference", "normalize_list"}
        and len(targets) != 1
    ):
        raise ValueError("this operation requires exactly one target block")
    payload: Any
    section_ids: list[str] = []
    if kind == "set_heading_level":
        level = args.get("level")
        if type(level) is not int or not 1 <= level <= 6:
            raise ValueError(
                "set_heading_level requires arguments.level as an integer from 1 to 6."
            )
        if level == blocks[targets[0]].heading_level:
            raise ValueError(
                f"Heading {targets[0]} already has level {level}. Omit this operation."
            )
        payload = SetHeadingLevelPayload(
            edit_type=EditType.SET_HEADING_LEVEL,
            block_id=targets[0],
            old_level=blocks[targets[0]].heading_level,
            new_level=level,
        )
    elif kind == "merge_blocks":
        if any(blocks[target].block_type is not BlockType.PARAGRAPH for target in targets):
            raise ValueError("paragraph joins require paragraph blocks")
        positions = [blocks[target].order_index for target in targets]
        intervening = revision.blocks[min(positions) : max(positions) + 1]
        if any(
            block.block_id not in targets and not is_furniture(block, revision)
            for block in intervening
        ):
            raise ValueError("paragraph joins cannot skip contractual content")
        text = " ".join(blocks[target].markdown.strip() for target in targets)
        fingerprint = content_fingerprint(text)
        payload = MergeBlocksPayload(
            edit_type=EditType.MERGE_BLOCKS,
            block_ids=targets,
            retained_block_id=targets[0],
            new_markdown=text,
            source_fragment_ids=[
                fragment.fragment_id
                for target in targets
                for fragment in blocks[target].source_fragments
            ],
            content_fingerprint_before=fingerprint,
            content_fingerprint_after=fingerprint,
        )
    elif kind == "remove_page_furniture":
        if not all(is_furniture(blocks[target], revision) for target in targets):
            raise ValueError("page-furniture removal requires marginal repeated source evidence")
        payload = RemovePageFurniturePayload(
            edit_type=EditType.REMOVE_PAGE_FURNITURE, block_ids=targets
        )
    elif kind == "update_image_reference":
        asset = next(
            (asset for asset in revision.assets if asset.asset_id == args.get("asset_id")), None
        )
        old_image = blocks[targets[0]].image
        if asset is None or old_image is None:
            raise ValueError("image repair must reference an existing registered asset")
        payload = UpdateImageReferencePayload(
            edit_type=EditType.UPDATE_IMAGE_REFERENCE,
            block_id=targets[0],
            old_uri=old_image.uri,
            new_uri=asset.uri,
            new_asset_id=asset.asset_id,
            alt_text=old_image.alt_text,
        )
    elif kind == "renumber_section":
        section = next(
            (section for section in revision.sections if section.heading_block_id == targets[0]),
            None,
        )
        if section is None or not section.numbering_label:
            raise ValueError("renumbering requires a numbered heading section")
        new_label = str(args.get("number", ""))
        if not re.fullmatch(r"\d+(?:\.\d+)*", new_label) or not any(
            (match := NUMBER.match(re.sub(r"^#+\s*", "", fragment.text_excerpt or "")))
            and match.group(1) == new_label
            for fragment in blocks[targets[0]].source_fragments
        ):
            raise ValueError("new numbering must appear in the cited PDF source")
        section_ids = [section.section_id]
        payload = RenumberSectionPayload(
            edit_type=EditType.RENUMBER_SECTION,
            section_id=section.section_id,
            old_label=section.numbering_label,
            new_label=new_label,
            rationale=intent.reason,
        )
    elif kind == "normalize_list":
        if blocks[targets[0]].block_type is not BlockType.LIST:
            raise ValueError("list normalization requires a list block")
        payload = NormalizeListPayload(edit_type=EditType.NORMALIZE_LIST, block_id=targets[0])
    elif kind == "associate_section_number":
        if len(targets) != 2:
            raise ValueError("section-number association requires number and heading block IDs")
        number, heading = blocks[targets[0]], blocks[targets[1]]
        if (
            not re.fullmatch(r"\d+(?:\.\d+)*\.?", number.markdown.strip())
            or not heading.heading_level
        ):
            raise ValueError("association must use a standalone existing number and heading")
        if abs(number.order_index - heading.order_index) != 1:
            raise ValueError("the number and heading must be adjacent")
        if not number.source_fragments or not heading.source_fragments:
            raise ValueError("section-number association requires sources for both blocks")
        payload = AssociateSectionNumberPayload(
            edit_type=EditType.ASSOCIATE_SECTION_NUMBER,
            number_block_id=number.block_id,
            heading_block_id=heading.block_id,
        )
    elif kind == "move_image":
        if len(targets) != 2 or blocks[targets[0]].block_type is not BlockType.IMAGE:
            raise ValueError("image movement requires image and existing anchor block IDs")
        image_pages = {fragment.page_index for fragment in blocks[targets[0]].source_fragments}
        anchor_pages = {fragment.page_index for fragment in blocks[targets[1]].source_fragments}
        if not image_pages.intersection(anchor_pages):
            raise ValueError("image placement requires source evidence on the anchor page")
        position = args.get("position", "after")
        image_sources = blocks[targets[0]].source_fragments
        anchor_sources = blocks[targets[1]].source_fragments
        if not any(
            image.page_index == anchor.page_index
            and image.bbox
            and anchor.bbox
            and (
                image.bbox.y0 >= anchor.bbox.y1
                if position == "after"
                else image.bbox.y1 <= anchor.bbox.y0
            )
            for image in image_sources
            for anchor in anchor_sources
        ):
            raise ValueError("image movement requires non-overlapping PDF reading-order evidence")
        payload = MoveImagePayload(
            edit_type=EditType.MOVE_IMAGE,
            block_id=targets[0],
            anchor_block_id=targets[1],
            position=args.get("position", "after"),
        )
    else:
        raise ValueError(f"unsupported edit operation: {kind}")
    evidence_id = identifier("ev")
    return EditOperation(
        operation_id="op_"
        + digest(
            revision.revision_id + ":" + json.dumps(intent.model_dump(mode="json"), sort_keys=True)
        )[:32],
        proposed_operation_id=intent.operation_id,
        document_id=revision.document_id,
        base_revision_id=revision.revision_id,
        sequence=sequence,
        edit_type=payload.edit_type,
        payload=payload,
        preconditions=OperationPreconditions(
            expected_content_sha256=revision.content_sha256,
            required_block_ids=targets,
            required_section_ids=section_ids,
            required_source_fragment_ids=sorted(sources),
        ),
        evidence=[
            EvidenceAnchor(
                evidence_id=evidence_id,
                block_ids=targets,
                source_fragment_ids=intent.evidence_fragment_ids,
                rationale=intent.reason,
            )
        ],
        audit=OperationAudit(
            actor="correction-agent",
            rationale=intent.reason,
            created_at=now(),
            evidence_ids=[evidence_id],
        )
        if kind == "renumber_section"
        else None,
        idempotency_key=digest(f"{revision.revision_id}:{intent.operation_id}"),
        created_at=now(),
    )


def render_markdown(blocks: list[DocumentBlock], *, anchors: bool = False) -> str:
    return (
        "\n\n".join(
            (f'<a id="{block.block_id}"></a>\n\n' if anchors else "") + block.markdown
            for block in sorted(blocks, key=lambda block: block.order_index)
        )
        + "\n"
    )


def apply_proposal(
    revision: DocumentRevision, proposal: CorrectionProposal, result_revision_id: str
) -> DocumentRevision:
    if set(operation.operation_id for operation in proposal.operations) <= set(
        revision.applied_operation_ids
    ):
        return revision
    validate_proposal_against_revision(proposal, revision)
    blocks = [block.model_dump(mode="json") for block in revision.blocks]
    assets = {asset.asset_id: asset for asset in revision.assets}
    for operation in proposal.operations:
        if operation.operation_id in revision.applied_operation_ids:
            continue
        by_id = {block["block_id"]: block for block in blocks}
        payload = operation.payload
        if isinstance(payload, SetHeadingLevelPayload):
            block = by_id[payload.block_id]
            block["heading_level"] = payload.new_level
            block["block_type"] = "heading"
            block["markdown"] = (
                "#" * payload.new_level + " " + re.sub(r"^#+\s*", "", block["markdown"])
            )
        elif isinstance(payload, RemovePageFurniturePayload):
            blocks = [block for block in blocks if block["block_id"] not in payload.block_ids]
        elif isinstance(payload, MergeBlocksPayload):
            retained = by_id[payload.retained_block_id]
            retained["original_markdown"] = "\n\n".join(
                by_id[block_id].get("original_markdown") or by_id[block_id]["markdown"]
                for block_id in payload.block_ids
            )
            retained["markdown"] = payload.new_markdown
            retained["source_fragments"] = [
                fragment
                for block_id in payload.block_ids
                for fragment in by_id[block_id]["source_fragments"]
            ]
            qualities = {by_id[block_id]["mapping_precision"] for block_id in payload.block_ids}
            retained["mapping_precision"] = (
                "unresolved"
                if "unresolved" in qualities
                else ("exact" if qualities == {"exact"} else "approximate")
            )
            retained["unresolved_reason"] = (
                "; ".join(
                    by_id[block_id].get("unresolved_reason") or "" for block_id in payload.block_ids
                ).strip("; ")
                or None
            )
            blocks = [
                block
                for block in blocks
                if block["block_id"] not in payload.block_ids
                or block["block_id"] == payload.retained_block_id
            ]
        elif isinstance(payload, UpdateImageReferencePayload):
            block = by_id[payload.block_id]
            asset = assets.get(payload.new_asset_id or "")
            if asset is None:
                raise ValueError("image edit references an unregistered asset")
            block["image"] = asset.model_dump(mode="json")
            block["markdown"] = block["markdown"].replace(
                f"]({payload.old_uri})", f"]({asset.uri})"
            )
        elif isinstance(payload, RenumberSectionPayload):
            section = next(
                section for section in revision.sections if section.section_id == payload.section_id
            )
            block = by_id[section.heading_block_id]
            match = re.match(r"^(#+\s*)" + re.escape(payload.old_label), block["markdown"])
            if match is None:
                raise ValueError("numbering precondition does not match the heading")
            block["markdown"] = (
                match.group(1) + payload.new_label + block["markdown"][match.end() :]
            )
        elif isinstance(payload, NormalizeListPayload):
            block = by_id[payload.block_id]
            block["markdown"] = re.sub(r"^(\s*)[*+•]\s+", r"\1- ", block["markdown"], flags=re.M)
        elif isinstance(payload, AssociateSectionNumberPayload):
            number, heading = by_id[payload.number_block_id], by_id[payload.heading_block_id]
            heading_text = re.sub(r"^#+\s*", "", heading["markdown"])
            heading["markdown"] = (
                "#" * heading["heading_level"]
                + " "
                + number["markdown"].strip()
                + " "
                + heading_text
            )
            heading["source_fragments"] = number["source_fragments"] + heading["source_fragments"]
            heading["original_markdown"] = (
                (number.get("original_markdown") or number["markdown"])
                + "\n\n"
                + (heading.get("original_markdown") or heading_text)
            )
            if number["mapping_precision"] != "exact":
                heading["mapping_precision"] = "approximate"
            blocks = [block for block in blocks if block["block_id"] != payload.number_block_id]
        elif isinstance(payload, MoveImagePayload):
            image = by_id[payload.block_id]
            blocks.remove(image)
            index = next(
                index
                for index, block in enumerate(blocks)
                if block["block_id"] == payload.anchor_block_id
            )
            blocks.insert(index + (1 if payload.position == "after" else 0), image)
        else:
            raise ValueError("edit application does not support this payload")
    revised = []
    for order, block in enumerate(blocks):
        block.update(
            revision_id=result_revision_id,
            order_index=order,
            original_markdown=block.get("original_markdown") or block["markdown"],
            content_sha256=digest(block["markdown"]),
        )
        revised.append(DocumentBlock.model_validate(block))
    result_payload = revision.model_dump(mode="json")
    result_payload.update(
        revision_id=result_revision_id,
        revision_number=revision.revision_number + 1,
        parent_revision_id=revision.revision_id,
        status="corrected",
        created_at=now(),
        artifact_uri="corrected.md",
        content_sha256=digest(render_markdown(revised)),
        blocks=[block.model_dump(mode="json") for block in revised],
        sections=[
            section.model_dump(mode="json")
            for section in derive_sections(revised, result_revision_id, revision.sections)
        ],
        validation_findings=[],
        applied_operation_ids=revision.applied_operation_ids
        + [
            operation.operation_id
            for operation in proposal.operations
            if operation.operation_id not in revision.applied_operation_ids
        ],
    )
    result = DocumentRevision.model_validate(result_payload)
    removed = {
        block_id
        for operation in proposal.operations
        if isinstance(operation.payload, RemovePageFurniturePayload)
        for block_id in operation.payload.block_ids
    }
    before = [block for block in revision.blocks if block.block_id not in removed]

    def content_words(block: DocumentBlock) -> str:
        text = re.sub(r"^#{1,6}\s+", "", block.markdown, flags=re.M)
        if block.block_type is BlockType.LIST:
            text = re.sub(r"^(\s*)[-*+•]\s+", r"\1", text, flags=re.M)
        if block.image is not None:
            return block.image.alt_text or ""
        return " ".join(text.split())

    # Reordering an image and joining paragraphs may change token boundaries.
    # Multiset comparison retains all words, numbers, punctuation, and repetitions.
    before_words = Counter(" ".join(content_words(block) for block in before).split())
    after_words = Counter(" ".join(content_words(block) for block in result.blocks).split())
    if (
        not any(
            isinstance(operation.payload, RenumberSectionPayload)
            for operation in proposal.operations
        )
        and before_words != after_words
    ):
        raise ValueError("post-edit validation detected changed or missing contractual content")
    before_tables = [block.markdown for block in before if block.block_type is BlockType.TABLE]
    if before_tables != [
        block.markdown for block in result.blocks if block.block_type is BlockType.TABLE
    ]:
        raise ValueError("post-edit validation detected damaged table content")
    return result


def deterministic_intents(
    revision: DocumentRevision, active: list[DocumentBlock]
) -> list[EditIntent]:
    intents: list[EditIntent] = []
    for block in active:
        evidence = [fragment.fragment_id for fragment in block.source_fragments]
        if not evidence:
            continue
        kind, args = "", {}
        if is_furniture(block, revision):
            kind = "remove_page_furniture"
        elif block.heading_level is not None:
            level = proposed_heading_level(block)
            if level != block.heading_level:
                kind, args = "set_heading_level", {"level": level}
        if kind:
            intents.append(
                EditIntent(
                    operation_id=identifier("op"),
                    edit_type=kind,
                    target_block_ids=[block.block_id],
                    arguments=args,
                    evidence_fragment_ids=evidence,
                    reason=(
                        "Source numbering or repeated marginal page content establishes this "
                        "structural edit."
                    ),
                )
            )
    content = [block for block in active if not is_furniture(block, revision)]
    for first, second in itertools.pairwise(content):
        if (
            first.block_type is not BlockType.PARAGRAPH
            or second.block_type is not BlockType.PARAGRAPH
        ):
            continue
        if not first.source_fragments or not second.source_fragments:
            continue
        source, following = first.source_fragments[-1], second.source_fragments[0]
        if (
            following.page_index == source.page_index + 1
            and source.bbox
            and following.bbox
            and source.bbox.y0 > source.page_frame.height_pt * 0.8
            and following.bbox.y1 < following.page_frame.height_pt * 0.18
            and not re.search(r"[.!?:;]$", first.markdown.strip())
            and second.markdown[:1].islower()
        ):
            intents.append(
                EditIntent(
                    operation_id=identifier("op"),
                    edit_type="merge_blocks",
                    target_block_ids=[first.block_id, second.block_id],
                    arguments={},
                    evidence_fragment_ids=[
                        fragment.fragment_id
                        for block in (first, second)
                        for fragment in block.source_fragments
                    ],
                    reason=(
                        "An unfinished sentence at the page bottom continues at the next page top."
                    ),
                )
            )
    for block in active:
        if block.image is None or block.image.resolved:
            continue
        candidates = [
            asset
            for asset in revision.assets
            if asset.alt_text and asset.alt_text == block.image.alt_text
        ]
        if len(candidates) == 1 and block.source_fragments:
            intents.append(
                EditIntent(
                    operation_id=identifier("op"),
                    edit_type="update_image_reference",
                    target_block_ids=[block.block_id],
                    arguments={"asset_id": candidates[0].asset_id},
                    evidence_fragment_ids=[
                        fragment.fragment_id for fragment in block.source_fragments
                    ],
                    reason="The reviewed asset registry identifies the same mapped image.",
                )
            )
    return intents
