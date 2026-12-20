"""Markdown block import and evidence-backed alignment to PDF text or OCR metadata."""

from __future__ import annotations

import hashlib
import io
import re
from collections import defaultdict
from contextlib import closing
from typing import Any

import pypdfium2 as pdfium
from pypdf import PdfReader

from agentic_doc_correction.contracts import (
    AssetReference,
    BlockType,
    BoundingBox,
    DocumentBlock,
    DocumentRevision,
    DocumentRevisionStatus,
    MappingPrecision,
    NumberingBasis,
    OriginalCoordinates,
    PageFrame,
    ProcessingSnapshot,
    Section,
    SourceFragment,
)
from agentic_doc_correction.persistence import now

IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
NUMBER = re.compile(r"^(\d+(?:\.\d+)*)(?:\.?\s+|$)")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalized(text: str) -> str:
    text = re.sub(r"^#{1,6}\s+", "", text.strip())
    return " ".join(text.split())


def markdown_text(text: str) -> str:
    lines = [line for line in text.splitlines() if not re.fullmatch(r"[|\s:\-]+", line)]
    return normalized(" ".join(lines).replace("|", " "))


def page_frames(pdf: bytes) -> list[PageFrame]:
    reader = PdfReader(io.BytesIO(pdf))
    if reader.is_encrypted:
        raise ValueError("encrypted PDFs must be decrypted before import")
    return [
        PageFrame(
            width_pt=float(page.cropbox.width) * float(page.user_unit),
            height_pt=float(page.cropbox.height) * float(page.user_unit),
            crop_origin_x_pt=float(page.cropbox.left),
            crop_origin_y_pt=float(page.cropbox.bottom),
            pdf_user_unit=float(page.user_unit),
            rotation_degrees=page.rotation % 360,
        )
        for page in reader.pages
    ]


def parse_markdown(
    document_id: str, revision_id: str, markdown: str, assets: dict[str, AssetReference]
) -> list[DocumentBlock]:
    """Keep exact original block text and one-based raw line references."""
    lines = markdown.splitlines()
    groups: list[tuple[int, int, str]] = []
    index = 0
    while index < len(lines):
        if not lines[index].strip():
            index += 1
            continue
        start = index
        fenced = lines[index].startswith("```") or lines[index].startswith("~~~")
        if fenced:
            fence = lines[index][:3]
            index += 1
            while index < len(lines) and not lines[index].startswith(fence):
                index += 1
            index = min(index + 1, len(lines))
        elif HEADING.match(lines[index]) or IMAGE.fullmatch(lines[index].strip()):
            index += 1
        else:
            index += 1
            while index < len(lines) and lines[index].strip() and not HEADING.match(lines[index]):
                index += 1
        groups.append((start + 1, index, "\n".join(lines[start:index])))

    blocks = []
    for order, (start, end, text) in enumerate(groups):
        heading = HEADING.match(text)
        image_match = IMAGE.fullmatch(text.strip())
        kind = BlockType.PARAGRAPH
        image = None
        if heading:
            kind = BlockType.HEADING
        elif image_match:
            kind = BlockType.IMAGE
            uri = image_match.group(2)
            image = assets.get(uri) or AssetReference(
                asset_id=f"asset_{digest(uri)[:24]}",
                uri=uri,
                resolved=False,
                alt_text=image_match.group(1),
            )
        elif text.startswith(("```", "~~~")):
            kind = BlockType.CODE
        elif "|" in text and re.search(r"\|\s*:?-{3,}", text):
            kind = BlockType.TABLE
        elif re.match(r"^\s*(?:[-*+•]|\d+[.)])\s", text):
            kind = BlockType.LIST
        block_id = f"blk_{digest(f'{document_id}:{start}:{text}')[:24]}"
        blocks.append(
            DocumentBlock(
                block_id=block_id,
                document_id=document_id,
                revision_id=revision_id,
                order_index=order,
                block_type=kind,
                markdown=text,
                original_markdown=text,
                heading_level=len(heading.group(1)) if heading else None,
                raw_line_start=start,
                raw_line_end=end,
                image=image,
                mapping_precision=MappingPrecision.UNRESOLVED,
                unresolved_reason="No source alignment has been established.",
                content_sha256=digest(text),
            )
        )
    return blocks


def derive_sections(
    blocks: list[DocumentBlock], revision_id: str, previous: list[Section] | None = None
) -> list[Section]:
    """Recompute direct membership, ordered children, and descendant source ranges."""
    existing = {section.heading_block_id: section for section in previous or []}
    sections: list[Section] = []
    stack: list[Section] = []
    sibling_orders: dict[str | None, int] = defaultdict(int)
    for block in blocks:
        if block.block_type is BlockType.HEADING:
            level = block.heading_level or 1
            while stack and stack[-1].level >= level:
                stack.pop()
            parent = stack[-1].section_id if stack else None
            title = re.sub(r"^#{1,6}\s+", "", block.markdown)
            number = NUMBER.match(title)
            prior = existing.get(block.block_id)
            section = Section(
                section_id=prior.section_id if prior else f"sec_{digest(block.block_id)[:24]}",
                document_id=block.document_id,
                revision_id=revision_id,
                title=title,
                level=level,
                parent_section_id=parent,
                order_index=sibling_orders[parent],
                block_ids=[block.block_id],
                heading_block_id=block.block_id,
                numbering_label=number.group(1) if number else None,
                original_number=(prior.original_number or prior.numbering_label)
                if prior
                else (number.group(1) if number else None),
                numbering_basis=NumberingBasis.SOURCE if number else NumberingBasis.NOT_APPLICABLE,
                mapping_precision=block.mapping_precision,
                unresolved_reason=block.unresolved_reason,
            )
            sibling_orders[parent] += 1
            if stack:
                stack[-1].child_section_ids.append(section.section_id)
            stack.append(section)
            sections.append(section)
        elif stack:
            stack[-1].block_ids.append(block.block_id)
    by_id = {block.block_id: block for block in blocks}
    by_section = {section.section_id: section for section in sections}
    for section in reversed(sections):
        pages = [
            fragment.page_index
            for block_id in section.block_ids
            for fragment in by_id[block_id].source_fragments
        ]
        for child_id in section.child_section_ids:
            child = by_section[child_id]
            if child.source_page_start is not None:
                pages.extend(
                    [child.source_page_start, child.source_page_end or child.source_page_start]
                )
        if pages:
            section.source_page_start, section.source_page_end = min(pages), max(pages)
    return sections


def metadata_candidates(metadata: dict[str, Any], frames: list[PageFrame]) -> list[dict[str, Any]]:
    """Official Mistral OCR pages/blocks and images, with pixel coordinates."""
    candidates = []
    for page in metadata.get("pages", []):
        index = page.get("index")
        if not isinstance(index, int) or not 0 <= index < len(frames):
            raise ValueError("OCR metadata references an invalid physical PDF page")
        dimensions = page.get("dimensions") or {}
        width, height = dimensions.get("width"), dimensions.get("height")
        if not width or not height:
            continue
        # A rotated OCR raster needs an explicit inverse transform. Leave it unresolved here.
        if frames[index].rotation_degrees != 0:
            continue
        for ordinal, item in enumerate((page.get("blocks") or []) + (page.get("images") or [])):
            names = ("top_left_x", "top_left_y", "bottom_right_x", "bottom_right_y")
            if not all(isinstance(item.get(name), (int, float)) for name in names):
                continue
            raw = [float(item[name]) for name in names]
            frame = frames[index]
            bbox = BoundingBox(
                x0=raw[0] * frame.width_pt / width,
                y0=raw[1] * frame.height_pt / height,
                x1=raw[2] * frame.width_pt / width,
                y1=raw[3] * frame.height_pt / height,
            )
            candidates.append(
                {
                    "page_index": index,
                    "bbox": bbox,
                    "text": markdown_text(str(item.get("content", ""))),
                    "image_id": item.get("image_id") or item.get("id"),
                    "raw": raw,
                    "source_id": str(item.get("id", f"page-{index}-block-{ordinal}")),
                    "type": item.get("type"),
                }
            )
    return candidates


def align_blocks(
    blocks: list[DocumentBlock], pdf: bytes, metadata: dict[str, Any] | None = None
) -> list[DocumentBlock]:
    frames = page_frames(pdf)
    candidates = metadata_candidates(metadata or {}, frames)
    used: set[tuple[int, int]] = set()
    used_metadata: set[tuple[int, str]] = set()
    with pdfium.PdfDocument(pdf) as document:
        page_texts: list[tuple[str, list[int]]] = []
        for page_index in range(len(document)):
            with closing(document[page_index]) as page, closing(page.get_textpage()) as text_page:
                raw = text_page.get_text_range()
            chars: list[str] = []
            offsets: list[int] = []
            for index, char in enumerate(raw):
                if char.isspace():
                    if chars and chars[-1] != " ":
                        chars.append(" ")
                        offsets.append(index)
                else:
                    chars.append(char)
                    offsets.append(index)
            page_texts.append(("".join(chars).strip(), offsets))
        results = []
        for block in blocks:
            target = markdown_text(block.markdown)
            all_matches = [
                item
                for item in candidates
                if (
                    (target and item["text"] == target)
                    or (block.image is not None and item["image_id"] == block.image.uri)
                )
            ]
            matches = [
                item
                for item in all_matches
                if (item["page_index"], item["source_id"]) not in used_metadata
            ]
            match = matches[0] if matches else None
            precision = (
                MappingPrecision.APPROXIMATE if len(all_matches) > 1 else MappingPrecision.EXACT
            )
            fragments = []
            if match is not None:
                used_metadata.add((match["page_index"], match["source_id"]))
                frame = frames[match["page_index"]]
                fragments.append(
                    SourceFragment(
                        fragment_id=f"frag_{digest(block.block_id + ':metadata')[:24]}",
                        document_id=block.document_id,
                        page_index=match["page_index"],
                        page_frame=frame,
                        bbox=match["bbox"],
                        mapping_precision=precision,
                        alignment_method="mistral_ocr_metadata",
                        text_excerpt=target,
                        source_block_id=f"ocr_{digest(match['source_id'])[:24]}",
                        original_coordinates=OriginalCoordinates(
                            provider="mistral",
                            coordinate_system="ocr_page_top_left",
                            unit="px",
                            raw_bbox=match["raw"],
                            raw_payload={"source_id": match["source_id"]},
                        ),
                        line_start=block.raw_line_start,
                        line_end=block.raw_line_end,
                    )
                )
            elif block.block_type is not BlockType.IMAGE and target:
                precision = (
                    MappingPrecision.APPROXIMATE
                    if sum(text.count(target) for text, _ in page_texts) > 1
                    else MappingPrecision.EXACT
                )
                for page_index, (text, offsets) in enumerate(page_texts):
                    start = text.find(target)
                    while start >= 0 and (page_index, start) in used:
                        start = text.find(target, start + 1)
                    if start < 0:
                        continue
                    used.add((page_index, start))
                    first, last = offsets[start], offsets[start + len(target) - 1]
                    with (
                        closing(document[page_index]) as page,
                        closing(page.get_textpage()) as text_page,
                    ):
                        boxes = [
                            text_page.get_charbox(index)
                            for index in range(first, last + 1)
                            if not text_page.get_text_range(index, 1).isspace()
                        ]
                    if not boxes:
                        continue
                    frame = frames[page_index]
                    # PDFium returns unrotated PDF canvas coordinates.
                    scale = frame.pdf_user_unit
                    bbox = BoundingBox(
                        x0=max(0, (min(box[0] for box in boxes) - frame.crop_origin_x_pt) * scale),
                        y0=max(
                            0,
                            frame.height_pt
                            - (max(box[3] for box in boxes) - frame.crop_origin_y_pt) * scale,
                        ),
                        x1=min(
                            frame.width_pt,
                            (max(box[2] for box in boxes) - frame.crop_origin_x_pt) * scale,
                        ),
                        y1=min(
                            frame.height_pt,
                            frame.height_pt
                            - (min(box[1] for box in boxes) - frame.crop_origin_y_pt) * scale,
                        ),
                    )
                    fragments.append(
                        SourceFragment(
                            fragment_id=f"frag_{digest(block.block_id + ':pdf-text')[:24]}",
                            document_id=block.document_id,
                            page_index=page_index,
                            page_frame=frame,
                            bbox=bbox,
                            mapping_precision=precision,
                            alignment_method="pdf_text",
                            original_text_start=first,
                            original_text_end=last + 1,
                            text_excerpt=target,
                            line_start=block.raw_line_start,
                            line_end=block.raw_line_end,
                        )
                    )
                    break
            values = block.model_dump(mode="json")
            if fragments:
                values.update(
                    source_fragments=[fragment.model_dump(mode="json") for fragment in fragments],
                    mapping_precision=precision.value,
                    unresolved_reason=None,
                )
            else:
                values["unresolved_reason"] = (
                    "No unique supported metadata or PDF text location was found."
                )
            results.append(DocumentBlock.model_validate(values))
    return results


def import_revision(
    document_id: str,
    revision_id: str,
    markdown: str,
    pdf: bytes,
    assets: dict[str, AssetReference],
    processing: ProcessingSnapshot,
    metadata: dict[str, Any] | None = None,
) -> DocumentRevision:
    blocks = align_blocks(parse_markdown(document_id, revision_id, markdown, assets), pdf, metadata)
    return DocumentRevision(
        revision_id=revision_id,
        document_id=document_id,
        revision_number=1,
        status=DocumentRevisionStatus.EXTRACTED,
        artifact_uri="raw.md",
        content_sha256=digest(markdown),
        created_at=now(),
        source_mapping_version="1.0.0",
        blocks=blocks,
        sections=derive_sections(blocks, revision_id),
        assets=list(assets.values()),
        processing=processing,
    )
