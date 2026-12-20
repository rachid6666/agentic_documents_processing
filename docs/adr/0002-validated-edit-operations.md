# ADR 0002: Validated Structured Edit Operations

- Status: Accepted
- Date: 2026-11-28

## Context

A model can propose plausible but unsafe document changes. Free-form Markdown replacement is difficult to audit, replay, or prove content-preserving. Contractual amounts, dates, clauses, and cross-references must remain stable.

## Decision

Represent corrections as discriminated structured `EditOperation` payloads. Every operation has:

- an operation ID and sequence;
- a base revision and result revision;
- revision content hash and required block/section/source IDs;
- evidence anchors using source/block/section IDs;
- a content-preserving payload;
- an audit record when numbering changes.

Schema validation is necessary but not sufficient. Semantic validation rejects stale revisions, unknown references, content-fingerprint changes, missing evidence, and unsupported edits. A deterministic apply step produces the next immutable revision and records applied operation IDs.

## Consequences

- The model has a narrower, auditable action space.
- Operations can be replayed idempotently and compared across models.
- Free-form rewriting requires a future explicit content-change workflow, not the structural correction path.
- Validation and apply code must remain provider-independent and heavily tested.