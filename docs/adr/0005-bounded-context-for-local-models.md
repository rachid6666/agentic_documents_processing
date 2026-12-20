# ADR 0005: Bounded Context for Local Models

- Status: Accepted
- Date: 2026-11-28

## Context

Qwen3 4B through Ollama has a small practical context budget and runs on local hardware. Sending an entire long contract can truncate critical content, increase latency, and make repairs unreliable. Long documents also exceed practical review latency.

## Decision

Build correction context deterministically from the target section/block neighbourhood and relevant validation findings. Enforce:

- configured input/output token budgets per profile;
- a maximum block/section selection window;
- an explicit cap on model planning calls;
- a separate cap on repair attempts;
- schema and semantic validation before apply;
- deterministic checkpoints after each bounded transition.

The model must not decide to traverse an unbounded document graph. Broader context requires a deliberate new context-builder strategy and evaluation evidence. For local models, prefer section-local context and return unresolved issues when evidence is outside the selected window.

## Consequences

- Local runs are more predictable and cheaper in latency.
- Cross-section evidence may require a later retrieval/expansion policy.
- Truncation and omitted-context state must be recorded rather than hidden.
- Repair loops cannot run forever or hide repeated failures.