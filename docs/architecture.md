# Architecture

## Implemented components

```mermaid
flowchart LR
  UI[React review workspace] --> API[FastAPI saved review APIs]
  API --> DB[(PostgreSQL revisions and ledger)]
  API --> Store[Immutable filesystem artifacts]
  API --> Queue[RQ and Redis]
  Queue --> Graph[Bounded LangGraph agent]
  Graph --> Edits[Validated deterministic edits]
  Graph --> Gateway[Shared model gateway]
  Gateway --> Providers[OpenAI / Ollama / DeepSeek]
  Gateway --> DB
  Edits --> DB
  UI --> PDF[PDF.js viewport and source overlays]
```

`api.py` handles authorized uploads, review queries, jobs, assets, and exports. `service.py` coordinates imports, fixture seeding, dispatch, OCR assembly, usage summaries, and ZIP creation. `storage.py` writes content-addressed immutable objects and validates asset paths. `persistence.py` stores documents, revisions, per-revision blocks, jobs/checkpoints/events, accepted/rejected operations, model calls, and cache entries. These backend modules live under `src/agentic_doc_correction/`.

`ingestion.py` parses Markdown into stable ordered blocks, imports canonical or OCR metadata, attempts PDF-text alignment, and derives sections. `correction.py` expands compact agent intents into canonical revision-preconditioned operations and applies supported edits to a working copy. `validation.py` checks evidence/reference ownership and fingerprints. `pipeline.py` adds post-edit coverage, hierarchy, image/mapping findings, reconciliation, and bounded repair.

`providers.py` defines shared requests/responses. `adapters.py` owns provider HTTP and usage normalization. `gateway.py` owns pending/final call records, retries, concurrency slots, reservations, precise cost, and application cache. `pricing.py` resolves versioned and time-bounded rate variants.

The React application uses generated domain contracts, safe GFM rendering, lazy image loading, a virtualized heading tree, paginated block loading, and one rendered PDF page. API wrappers and UI state remain frontend types.

## Processing flow

```mermaid
flowchart TD
  Import[Immutable PDF and extraction import] --> Align[Parse blocks and align evidence]
  Align --> Inspect[Inspect headings and propose current outline]
  Inspect --> Window[Select bounded block window]
  Window --> Plan[One agent plans edits or evidence requests]
  Plan --> Tools[Read blocks / neighbors / page / outline / optional image]
  Tools --> Plan
  Plan --> Apply[Validate and apply edits transactionally]
  Apply --> Repair[Specific validation errors and capped repair]
  Repair --> Plan
  Apply --> Window
  Window --> Reconcile[Reconcile sections and source ranges]
  Reconcile --> Review[Saved revision and review findings]
  Review --> Export[Markdown and supporting ZIP artifacts]
```

The initial global outline is derived from current heading evidence. It distinguishes extracted levels from numbering-based proposed levels, reusing the deterministic baseline heuristic. Proposed levels remain hypotheses for the model to check against source evidence and document conventions. Model calls prioritize relevant ancestors and carry an explicit allowed-target list. Models can record outline concerns and change supported heading levels. A dedicated full-document outline model is future evaluation work.

Runtime prompt v2 requests `AgentReply` intents. The application expands them to canonical `CorrectionProposal` and `EditOperation` contracts. Supported runtime edits include heading levels, existing-number association, page furniture, paragraph joins, list markers, audited source-backed numbering, image-reference repair, and evidence-backed image placement. Canonical split/section-move/general replacement contracts are reserved for future implementation and rejected by the runtime apply path.

## Recovery and transactions

LangGraph state contains IDs, window cursors, counters, bounded tool results, proposed intents, errors, processing configuration, and a resume phase. SQL job checkpoints persist after node transitions. Application persistence owns checkpoints. Native LangGraph saver integration remains available as a future choice.

Accepted operations, immutable working revisions, and the advancing checkpoint commit together. Final reconciliation and the document's current-revision pointer commit with terminal job state. A per-run PostgreSQL advisory lock prevents duplicate workers. Provider responses enter cache and the ledger before graph progress advances, allowing response reuse after an interruption.

Every dispatched model attempt first gets a pending ledger row and spend reservation. Unknown failed/interrupted billing retains its reservation. An interrupted request requires billing reconciliation before redispatch. Completed cache reuse records provenance and zero incremental API spend. Import fingerprints and submission keys resolve duplicate requests transactionally.

RQ runs long jobs in Compose and retries worker failures. Provider retries are bounded inside the shared gateway. Application failures remain persisted and can be resumed through the API/UI. Cancellation takes effect at safe boundaries, including before a model request. The thread quickstart uses same-process run locks and supports a single backend process.

## Deployment boundaries

Local storage implements an artifact interface and uses atomic content-addressed writes. PostgreSQL starts with `create_all`. Client schema adaptation, migrations, object storage, per-user document permissions, and production frontend hosting are subsequent deployment milestones.

The application supports the documented OCR payload and data-URL request. Client payload compatibility and EU OCR availability require a real sample and deployment credentials. Rotated OCR rasters currently fall back to PDF-text alignment. Scanned PDFs without usable OCR locations remain unresolved.

The Markdown parser supports common block-level GFM. Complex inline images/tables and long-document performance thresholds need client-corpus validation.
