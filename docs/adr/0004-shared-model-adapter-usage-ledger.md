# ADR 0004: Shared Model Adapter and Usage Ledger

- Status: Accepted
- Date: 2026-11-28

## Context

DeepSeek, local Ollama, and Mistral expose different SDKs, token semantics, reasoning accounting, caching, pricing, and failure behavior. Direct provider calls would fragment security, retries, and cost tracking.

## Decision

All runtime model calls go through one provider protocol that accepts a bounded request and returns normalized text and usage. Provider-specific behavior belongs only in adapters. A separate usage-recording path persists a `ModelCallRecord` for every attempt.

Records distinguish:

- extraction versus correction/evaluation/graphify stage;
- actual, estimated, partial, unavailable, and application-cache-reuse usage;
- input, cached input, uncached input, output, and provider-specific reasoning tokens;
- known, unknown, local-zero, included, and application-cache billing;
- pricing snapshot with source/effective date when supplied;
- retries, latency, errors, and failed-request billing uncertainty.

The pricing calculator never invents a rate. Local API spend is zero and hardware costs are explicitly excluded.

## Consequences

- Provider changes do not leak into LangGraph nodes or the UI.
- Every result can be reproduced against its configuration and pricing snapshot.
- Adapter-specific tests and paid opt-in integration checks are required.
- Unknown data remains visible rather than being silently converted to zero.