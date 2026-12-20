---
name: preserve-source-mapping
description: Maintain stable block, section, and PDF source-fragment mappings across revisions, edits, export, and review navigation. Use when changing IDs, coordinates, cross-page joins, revision ownership, unresolved alignments, or persistence of navigation state.
---

# Preserve Source Mapping

## Trigger

Use this skill for mapping schemas, source fragments, coordinate conversion, revision updates, edit-induced mapping changes, export traceability, or the data contract consumed by section/PDF navigation.

## Required inputs

- the raw `DocumentSnapshot` and any corrected revision involved;
- `docs/source-mapping.md` and the canonical models in `src/agentic_doc_correction/contracts/`;
- the reviewed examples in `fixtures/dev/synthetic-contract-v1/`;
- the PDF page frames, page rotations, and printed labels available from extraction or the fixture;
- for any edit, the affected block/section IDs and all contributing fragment IDs.

## Workflow

1. Keep `document_id` ownership explicit on the document, revisions, blocks, sections, and fragments. Every block and section records its revision ID.
2. Treat source fragments and original extraction payloads as immutable evidence. Preserve raw coordinates in `original_coordinates` when they aid debugging or re-alignment.
3. Use stable opaque IDs. Across revisions, retain a block/section ID when the entity remains the same; create a new ID for a new entity and never recycle a retired ID.
4. Store each block's `source_fragments` as an ordered list. A joined paragraph keeps every contributing fragment, even when the fragments span pages or non-contiguous regions.
5. Use canonical PDF points with a top-left origin of the unrotated page. `page_index` is zero-based. Keep `printed_page_label` separate from physical page indexing. Validate every box against the unrotated page frame and record the page rotation.
6. Convert to the viewer's PDF coordinate frame only at the rendering boundary. Use the CropBox-origin and UserUnit conversion in `docs/source-mapping.md`, then let PDF.js account for page rotation and zoom. Test rotations 0/90/180/270.
7. After each applied edit, compute the new revision mapping explicitly. Merges union source fragments; splits partition and retain them; heading/level changes update section membership without discarding evidence; furniture removal marks removed blocks in the audit, not in the corrected mapping.
8. Set mapping precision to `exact`, `approximate`, `page_only`, `section_only`, or `unresolved`. Never fabricate a box. Missing or ambiguous locations require `unresolved_reason`.
9. Persist the mapping version and document revision. A section selection resolves to its heading/content blocks; a paragraph selection resolves directly to its source fragments. Keep cross-page sources visible in navigation.

## Expected outputs

- updated canonical records with stable IDs and revision ownership;
- a mapping version and revision linkage;
- source-fragment preservation evidence for joins/splits;
- explicit unresolved states and reasons;
- coordinate-conversion tests in `tests/frontend/mapping.test.ts` and navigation checks in `tests/e2e/review.spec.ts`;
- fixture/hash updates when reviewed fixture data changes.

## Checks

```powershell
python tools/validate_fixture.py
python tools/generate_contracts.py --check
python -m pytest tests/test_contracts.py tests/test_fixture.py
python -m ruff check .
python -m mypy src tools tests
```

## Incomplete or ambiguous inputs

The real Mistral extraction metadata, image representation, and client database schema are unresolved. Keep provisional mappings distinguishable and adapt through an extractor adapter. If a bbox, page frame, or rotation is absent, retain an unresolved/section-only state rather than deriving one from prose. Do not infer a source page from block order alone.