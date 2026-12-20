# ADR 0003: Versioned Source Mappings and Explicit Coordinate Frame

- Status: Accepted
- Date: 2026-11-28

## Context

The review UI must navigate from corrected sections and paragraphs to the original PDF. PDFs may have crop boxes, page rotation, and extractor metadata with unknown conventions. A block may have multiple fragments across pages.

## Decision

Use mapping version `1.0.0` and `pdf_top_left_v1`:

- PDF points, 1/72 inch;
- top-left origin of the unrotated CropBox;
- zero-based `page_index`;
- separate optional `printed_page_label`;
- stored page width/height and normalised clockwise rotation;
- multiple ordered source fragments per block;
- explicit exact/approximate/section-only/unresolved precision;
- raw extractor coordinates retained separately for debugging.

Every revision records its source-mapping version and coordinate convention. Viewer-specific conversion such as PDF.js bottom-left transformation stays at the rendering adapter boundary. Revisions are immutable, and edits update mappings by explicit rules.

## Consequences

- UI and persistence share one stable coordinate contract.
- Rotation/zoom cannot alter stored evidence.
- Real Mistral payloads and the selected viewer must be verified against this convention.
- Missing bboxes remain unresolved rather than being inferred from order.