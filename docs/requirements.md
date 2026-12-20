# Requirements and acceptance

## Confirmed requested outcomes

The user requires one corrected Markdown file per infrastructure contract, immutable original artifacts, section/paragraph traceability to the PDF, preserved wording and assets, inspectable agent edits, and configurable providers. OpenAI replaces Mistral as the default correction provider following the December 20, 2026 instruction. PDF extraction uses local Docling. The existing confidential-document policy requires EU or local processing.

The expanded implementation request adds React/Vite/PDF.js, FastAPI/Pydantic, LangGraph, PostgreSQL, RQ/Redis, filesystem artifacts, and Docker Compose. The repository was empty before this work, so these technologies follow the requested defaults.

## Acceptance contracts

| Outcome | Implemented path and verification |
| --- | --- |
| Import PDF plus raw Markdown independently of OCR | Multipart `/api/documents`, UI import, byte-preservation and browser tests |
| Start from a PDF alone | Normal UI upload queues local Docling extraction and creates the raw Markdown revision |
| Optional extraction metadata and images | Canonical snapshot or documented Mistral OCR JSON, safe raster ZIP, immutable input artifacts |
| Review saved sections and paragraphs | Revision-bound APIs, section tree, full-document view, PDF source overlay |
| Cross-page paragraph navigation | Multiple source fragments, deterministic join, two-page fixture and browser tests |
| Correct structure with one bounded agent | LangGraph windows, evidence tools, JSON intents, precondition/content validators, capped repair |
| Inspect failures and incomplete outcomes | Persisted job states, audit log, usage ledger, visible findings, cancel/resume |
| Preserve contractual values, tables, and images | Fingerprints, supported edit whitelist, exact table checks, source unions, portable export |
| Account for model activity | Pending/final ledger entries, retry/cache provenance, Decimal pricing, reservations, unknown costs |
| Switch providers without graph changes | Shared request/response protocol, adapters, configuration profiles |
| Export one Markdown document | ZIP with `document.md`, mappings, assets, correction/validation and cost reports |

Live hosted-provider acceptance requires credentials, approved rates, and a deployment test. Independent document-quality acceptance requires reviewed client/public examples. Synthetic success establishes fixture behavior.

## Reversible project defaults

- Schema and mapping versions start at `1.0.0`. Version runtime prompts independently and record their hashes.
- Physical PDF points use the unrotated CropBox top-left convention.
- SQLite/thread mode supports a lightweight local quickstart. Compose uses PostgreSQL/RQ as requested.
- Uploads default to 50 MiB per file, 2,000 PDF pages, and 500 raster assets. Environment settings control these limits.
- A shared optional bearer token protects the single workspace. Client identity and tenant requirements remain open.
- Exports use the project ZIP contract until the client supplies its required format.
- Text alignment attempts whitespace-normalized matches within individual pages. Repeated matches are approximate. Unsupported layouts remain unresolved.

## Provisional external assumptions

The adapter supports the current documented Mistral OCR `pages`, `blocks`, `images`, and raster dimensions. The client's actual extraction JSON has not been supplied. Its image representation, graph/database schema, source-coordinate conventions, and required export contract need confirmation. Retain unrecognized metadata unchanged and show unresolved alignments.

The standard OpenAI profile declares unspecified residency and accepts public or internal documents. EU regional endpoints and allowlists express routing intent. The client must confirm the chosen account/deployment, service availability, processing/storage locations, retention, and contractual residency requirements for confidential processing.
