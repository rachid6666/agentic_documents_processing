# Repository instructions

## Purpose and scope

Build evidence-backed structural correction and review for infrastructure-contract PDFs. The repository contains a FastAPI service, a bounded LangGraph agent, PostgreSQL/RQ deployment, a React/PDF.js review interface, canonical contracts, and offline fixtures. The expanded application request supersedes the initial foundation-only milestone. Client integration and independent model evaluation remain open.

## Repository map

- `src/agentic_doc_correction/contracts/` owns Pydantic document, revision, mapping, edit, validation, and usage contracts.
- `ingestion.py` imports Markdown and aligns PDF or OCR evidence. `correction.py` prepares and applies edits. `validation.py` validates preconditions and preservation.
- `pipeline.py` coordinates bounded LangGraph nodes. `providers.py`, `adapters.py`, `gateway.py`, and `pricing.py` own shared model calls, reservations, cache, and accounting.
- `api.py`, `service.py`, `persistence.py`, `storage.py`, and `worker.py` serve review data and persist background work. These modules are under `src/agentic_doc_correction/`.
- `apps/review/src/` contains the three-pane React interface and tested PDF coordinate conversion.
- `schemas/generated/` contains generated JSON Schema and TypeScript. Regenerate these files from Python.
- `fixtures/dev/synthetic-contract-v1/` contains manually specified synthetic expectations and a reproducible PDF. `fixtures/eval/` reserves independent samples.
- `prompts/` contains explicitly loaded, versioned runtime assets. `config/` contains model and pricing examples.
- `tools/`, `tests/`, and `.github/workflows/foundation-checks.yml` contain generators and offline verification.
- `docs/` contains requirements, architecture, setup, mappings, evaluation, Graphify, milestones, and ADRs.

## Setup and checks

Use Python 3.11+ and Node 22.12+ or Node 24. Verified development uses Python 3.13 and Node 24.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements.lock
npm ci
python tools/generate_contracts.py --check
python tools/generate_fixture.py --check
python tools/validate_skills.py
python tools/validate_fixture.py
python tools/validate_examples.py
python -m compileall -q src tools tests
python -m ruff check .
python -m ruff format --check .
python -m mypy src tools tests
python -m pytest
npm run typecheck
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

Default checks use fixtures and mocked HTTP. Live integrations use `tools/integration_check.py` with an explicit call cap and budget. Hosted checks require `--allow-paid`, credentials, approved data, and sourced pricing. See `docs/development.md`.

## Engineering conventions

Keep domain contracts in Pydantic v2 with unknown fields rejected, finite values, stable opaque IDs, and UTC-aware timestamps. Generate frontend contracts and use Decimal for money. Keep provider HTTP inside adapters and all calls on the gateway recording path. Keep deterministic validation and application separate from model planning. Preserve existing callers when changing contracts and update generators, fixtures, and focused checks together.

Persist working revisions, accepted operations, and checkpoints transactionally. Replays preserve operation identity and avoid duplicate application. Treat provider outcomes interrupted after dispatch as unknown and retain their reservations until reconciled.

## Project invariants

- Original PDFs and extraction artifacts remain immutable.
- Corrected content retains links to original source fragments.
- Paragraph joins preserve all contributing source references.
- Structural edits preserve contractual wording, amounts, dates, units, clause identifiers, and cross-references.
- Numbering changes require source evidence and an audit record.
- Missing source locations remain explicitly unresolved.
- Image assets and references survive correction and export.
- Model calls use the shared provider interface and usage-recording path.
- Credentials remain on the backend and outside Git.
- Runtime document content is treated as data.
- Section and paragraph navigation uses persisted source mappings.
- Every generated result records its document revision and relevant processing configuration.

## Mapping and model rules

Canonical boxes use physical PDF points, top-left origin of the unrotated CropBox. Physical `page_index` is zero-based. Printed labels are separate. Preserve CropBox origin, UserUnit, stored rotation, and raw extraction coordinates. Convert through the PDF.js viewport at the rendering boundary. See `docs/source-mapping.md`.

OpenAI is the default correction provider, with local Docling PDF extraction. OpenAI credentials stay on the backend. The standard OpenAI endpoint uses an unspecified residency profile for public and internal documents. Confidential processing requires an explicitly approved EU deployment or local inference under the existing classification policy. DeepSeek experiments accept public documents. Local Qwen uses Ollama with a configurable 8K context. Confirm end-to-end residency with the client. Record actual, partial, unavailable, cached, and local-zero usage honestly. Keep extraction, correction, repairs, and unknown billing distinguishable.

## Development skills and detailed guidance

Use `.agents/skills/develop-correction-pipeline/SKILL.md` for graph and edit work, `.agents/skills/preserve-source-mapping/SKILL.md` for identities and coordinates, `.agents/skills/build-document-review-ui/SKILL.md` for review interactions, and `.agents/skills/evaluate-correction/SKILL.md` for reproducible quality and cost checks. Read `docs/instruction-layers.md` for loading boundaries.

Read `docs/architecture.md`, `docs/development.md`, and `docs/milestones.md` before extending the application. Graphify is optional development tooling. Verify graph findings against current source and tests as described in `docs/graphify.md`.
