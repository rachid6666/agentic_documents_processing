# Source mapping and coordinates

## Canonical convention

Mapping version `1.0.0` uses `pdf_top_left_v1`. Each fragment owns a physical zero-based `page_index`. Viewer page numbers add one. Optional printed labels remain display metadata.

The page frame describes the unrotated PDF CropBox. `width_pt` and `height_pt` use physical PDF points at 1/72 inch. `crop_origin_x_pt` and `crop_origin_y_pt` retain the CropBox lower-left origin in raw PDF user space. `pdf_user_unit` converts raw PDF units to physical points. `rotation_degrees` stores normalized clockwise `/Rotate` at 0/90/180/270.

Canonical bbox x increases right and y increases down from the unrotated CropBox top-left. Positive-area boxes must fit inside this frame. Persisted boxes use PDF points. `original_coordinates` keeps extractor units, origin description, raw bbox, and useful original IDs for debugging.

## PDF.js conversion

Convert canonical coordinates to raw PDF user space, then use the page viewport. The implementation is `apps/review/src/mapping.ts`.

```text
u = page_frame.pdf_user_unit
cx = page_frame.crop_origin_x_pt
cy = page_frame.crop_origin_y_pt
H = page_frame.height_pt
pdfRect = [cx + x0/u, cy + (H-y1)/u, cx + x1/u, cy + (H-y0)/u]
```

```typescript
const viewport = page.getViewport({ scale, rotation });
const rect = viewport.convertToViewportRectangle(pdfRect);
```

The viewport applies zoom, CropBox offset, UserUnit, and display rotation. The page renderer and overlay use the same viewport dimensions and rotation. Avoid an additional CSS rotation. Canonical coordinates remain unchanged when users rotate or zoom.

Unit tests exercise all four rotations, zoom, nonzero crop origins, UserUnit 2, page-only mappings, and unresolved mappings. Browser tests verify source overlays through page changes, zoom, and rotation.

## Identities and revisions

Documents own immutable original artifacts. A revision owns an immutable content/mapping snapshot. Blocks and sections have stable opaque IDs within the lineage and explicit document/revision owners. A fragment identifies original evidence and survives edits unchanged.

Heading-level edits retain the heading block and its section identity. A paragraph join retains its first block ID, all contributing fragments in reading order, and original extracted texts. Section membership, ordered children, parentage, and descendant page ranges are derived after edits. Content before any heading remains accessible through the virtual `document` selection.

Operations name the exact base revision, content hash, required block/section/fragment IDs, and evidence. Application-generated operation IDs are scoped to the revision and intent. The model's proposed ID remains recorded. Repeated application is idempotent. Stale navigation IDs/revisions are rejected by the API.

## Precision and alignment

| State | Persisted meaning | Viewer behavior |
| --- | --- | --- |
| `exact` | Supported concrete source region | Page navigation and bbox highlight |
| `approximate` | Supported region with alignment uncertainty | Page navigation and visibly approximate highlight |
| `page_only` | Physical page known, region unknown | Page navigation without a bbox |
| `section_only` | Section context known, region unknown | Context navigation without a precise highlight |
| `unresolved` | Trustworthy location unavailable | Explicit unavailable reason |

Empty fragments require an unresolved block and reason. A known page-only fragment carries a real page frame. Missing page/region information remains explicitly unresolved.

The importer prioritizes supported metadata locations. Current documented Mistral OCR raster coordinates scale to physical PDF points using each page's raster dimensions. Rotated OCR rasters currently fall back to PDF-text alignment. Raw coordinates remain attached.

Without useful metadata, the importer attempts whitespace-normalized text alignment using actual PDFium character boxes. Repeated matches are approximate and assigned in extraction order. Scans, damaged text, complex tables, and already-combined cross-page blocks can remain unresolved.

## Cross-page sources and UI selection

A block stores an ordered list of fragments, each with its own page index, frame, bbox, excerpt, and alignment method. Joins retain this union across pages. Selecting a section fetches its direct blocks and exposes child-section links and descendant page range. Selecting a paragraph fetches all saved fragments. Fragment controls navigate each source page without another model request.

Original raw blocks remain accessible through immutable revisions and original-content text. Furniture removal is audited. ZIP export contains the current revision's blocks, sections, fragments, and mappings alongside one anchored Markdown file and assets.
