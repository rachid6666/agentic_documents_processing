---
name: build-document-review-ui
description: Build or change the React and TypeScript review experience connecting section/paragraph selection to the source PDF and corrected Markdown. Use for viewer interaction, source highlighting, navigation, zoom/rotation, mapping-quality display, and long-document loading; not for backend correction logic.
---

# Build Document Review UI

## Trigger

Use this skill when implementing the review interface, section tree, paragraph selection, Markdown pane, PDF viewer, source overlay, or loading strategy. The application is in `apps/review/src/`. `App.tsx` owns selection and panes, `PdfPane.tsx` renders React-PDF, and `mapping.ts` performs canonical-to-viewport conversion.

## Required inputs

- generated frontend contracts from `schemas/generated/frontend-contracts.ts`;
- a `DocumentSnapshot` with persisted blocks/sections/source fragments;
- the canonical coordinate rules in `docs/source-mapping.md`;
- the reviewed fixture PDF and mapping under `fixtures/dev/synthetic-contract-v1/`;
- React-PDF and the actual PDF.js viewport API used in `apps/review/src/PdfPane.tsx`.

Read `docs/architecture.md` and `docs/adr/0003-versioned-source-mappings.md` before designing the selection model. Treat generated contracts as read-only.

## Workflow

1. Load document metadata, revision, section tree, block order, and source-fragment IDs from the canonical contracts. Keep the selected section ID, block/paragraph ID, page index, and zoom/rotation as view state, not replacement document data.
2. Render the section tree in persisted order. Selecting a section resolves to its heading and direct block membership; selecting a paragraph resolves to that block and all of its source fragments.
3. Send PDF navigation through the source mapping: choose the first relevant page, then highlight every intersecting fragment. Cross-page blocks show a grouped affordance and allow moving between source pages without losing the paragraph selection.
4. Convert canonical top-left PDF-point boxes to the viewport only in one mapping utility. Apply the stored page rotation and current zoom using the viewer's viewport conversion. Do not mix CSS pixels, PDF bottom-left points, and source pixels in the same coordinate field.
5. Use the PDF library's page viewport API with the stored `/Rotate` value. Convert through the CropBox origin and UserUnit equations in `docs/source-mapping.md`, then use the PDF.js viewport. Preserve nonzero crop origins and all four rotations. Add tests for all four rotations and zoom levels.
6. Zoom and rotation are presentation state. They must never mutate persisted boxes, page indexes, fragment order, or mapping precision.
7. Represent `exact`, `approximate`, `section_only`, and `unresolved` distinctly. Never draw a fabricated highlight for unresolved mappings; show the page/block context and an explicit reason.
8. Virtualize or window the section tree and long Markdown; load PDF pages and image assets lazily. Keep selection stable across pagination and async rendering.
9. Keep keyboard selection, focus transfer, and visible loading/errors in scope so navigation remains usable for long contracts.

## Expected outputs

- a typed selection state and source-resolution helper;
- section tree and Markdown/PDF panes sharing stable IDs;
- source highlighting with cross-page navigation;
- zoom/rotation-aware coordinate conversion tests;
- mapping-quality and unresolved-state UI;
- accessible loading, empty, and error states;
- no changes to generated contracts by hand.

## Checks

Use `npm ci`, `npm run typecheck`, `npm test`, `npm run build`, and `npm run test:e2e` from the root workspace, plus the canonical fixture checks below. Browser tests live in `tests/e2e/review.spec.ts` and coordinate tests in `tests/frontend/mapping.test.ts`.

```powershell
python tools/generate_contracts.py --check
python tools/validate_fixture.py
python -m pytest tests/test_contracts.py tests/test_fixture.py
```

Keep frontend unit tests offline and deterministic; a browser/PDF integration check may be separate.

## Incomplete or ambiguous inputs

React-PDF is the implemented viewer. Client target browsers, long-document performance thresholds, and actual Mistral image metadata remain open. Keep coordinate conversion in the shared mapping utility and retain the current fixture interactions. If a mapping is unresolved, preserve the state rather than substituting block order or page number guesses.