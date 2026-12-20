---
name: develop-correction-pipeline
description: Design or modify the bounded LangGraph correction workflow that turns a mapped extraction revision into validated structured edit operations. Use for graph state, node boundaries, model calls, repair loops, checkpointing, and deterministic edit application; use the sibling skills for mapping-only, UI-only, or evaluation-only work.
---

# Develop Correction Pipeline

## Trigger

Use this skill when implementing or changing the correction orchestrator, its graph state, context selection, model-planning nodes, validation/repair loop, checkpoints, or deterministic edit application.

## Required inputs

Before changing the workflow, identify:

- the target raw or corrected `DocumentRevision` and its source mappings;
- the exact prompt ID/version/hash under `prompts/`;
- the selected profile from `config/models.example.yaml` and its data classification;
- token, time, concurrency, retry, repair, and per-document cost budgets from `.env.example`;
- the pricing snapshot from `config/pricing.yaml`;
- one reviewed development fixture or an explicitly independent evaluation sample.

Read `docs/architecture.md`, `docs/adr/0002-validated-edit-operations.md`, `docs/adr/0005-bounded-context-for-local-models.md`, and the canonical models in `src/agentic_doc_correction/contracts/`. Do not copy schema definitions into graph code or tests.

The workflow lives in `src/agentic_doc_correction/pipeline.py`. Edit preparation/application lives in `src/agentic_doc_correction/correction.py`. Provider adapters and ledger/budget enforcement live in `src/agentic_doc_correction/adapters.py` and `src/agentic_doc_correction/gateway.py`. SQL jobs/revisions are in `src/agentic_doc_correction/persistence.py`.

## Workflow

1. Define a typed graph state containing only IDs, bounded selected context, model response metadata, proposed operations, validation findings, attempt counters, checkpoint IDs, and terminal status. Keep full artifacts in the artifact store, not graph state.
2. Put deterministic boundaries around model work: preflight, bounded context builder, bounded model planner, schema validation, semantic/precondition validation, deterministic apply, post-edit validation, and an optional capped repair node.
3. Build context by document revision and block/section IDs. Respect the selected profile's input/output budgets; for Qwen prefer section-local neighborhoods and never send the entire long document by default.
4. Invoke models only through the provider protocol in `src/agentic_doc_correction/providers.py`. Create a pending ledger record and spend reservation before every dispatched request. Persist final usage/cache provenance before exposing a result. Keep failed or interrupted billing explicitly unknown.
5. Require compact model output to conform to `AgentReply` from `src/agentic_doc_correction/correction.py`, then expand it into canonical `CorrectionProposal` and `EditOperation` payloads. Reject unknown fields, arbitrary prose edits, missing evidence, stale revision hashes, and invalid references.
6. Validate operations against the exact `base_revision_id`, content preconditions, allowed block/section IDs, and source-fragment ownership. Apply edits in sequence with an idempotency key derived from operation identity and base revision.
7. Persist the resume phase after node transitions. Commit accepted operations, working revisions, and advancing checkpoints together. The application currently owns SQL checkpoints. Re-running an applied operation ID must be a no-op, not a duplicate edit or duplicate model charge.
8. Cap repair attempts from configuration. On exhaustion, return a terminal validation failure with findings and unresolved issues; do not silently accept a partial or altered document.
9. Prove behavior with offline fixture tests. Paid provider checks belong in a separately opted-in integration command with fixed budgets.

## Structured edit constraints

- Use the currently supported runtime edits listed in `docs/architecture.md`. Canonical split, general replacement, and section-move contracts require subsequent runtime implementation.
- Never summarize, paraphrase, translate, or change contractual wording, amounts, dates, units, clause identifiers, or cross-references.
- Preserve the union of source fragments when merging or splitting. Keep stable block IDs where the contract permits; never reuse an ID for unrelated content.
- Numbering changes require explicit source evidence plus `OperationAudit`.
- Mark unsupported or ambiguous corrections as unresolved issues.

## Expected outputs

A reviewed design or implementation that includes:

- typed graph state and explicit node boundaries;
- provider-independent calls and usage records for every request;
- prompt and processing snapshots bound to the output revision;
- validated structured operations and deterministic application;
- checkpoint/idempotency evidence;
- offline tests for schema rejection, stale revision, content preservation, source retention, repair cap, and replay.

## Checks

Run the smallest relevant subset, then the foundation suite:

```powershell
python tools/validate_fixture.py
python tools/generate_contracts.py --check
python -m pytest tests/test_contracts.py tests/test_fixture.py
python -m ruff check .
python -m mypy src tools tests
```

## Incomplete or ambiguous inputs

Use supported metadata or PDF-text alignment and retain unrecognized input artifacts. Keep missing locations explicitly unresolved. Unconfigured providers return visible configuration errors while fixture and raw-Markdown review remain usable. Ambiguous edits produce review findings and preserve the original wording. Confirm client-specific formats against actual samples.