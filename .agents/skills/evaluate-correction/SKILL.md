---
name: evaluate-correction
description: Evaluate correction quality, content and image preservation, mapping fidelity, and reproducible model costs against reviewed fixtures and separate independent samples. Use for metrics, comparisons, regression gates, token accounting, retries, latency, or paid integration budgets.
---

# Evaluate Correction

## Trigger

Use this skill when defining or running correction evaluations, comparing DeepSeek, local Qwen, and Mistral, setting acceptance thresholds, reviewing regressions, or reporting usage and cost. Do not tune expected outputs on the independent evaluation samples.

## Required inputs

- the reviewed development fixture in `fixtures/dev/synthetic-contract-v1/` and its manifest hashes;
- independent public samples under `fixtures/eval/`, kept separate from development fixtures;
- exact prompt ID/version/hash under `prompts/`;
- model profile and parameters from `config/models.example.yaml`;
- pricing snapshots from `config/pricing.yaml`;
- token, time, retry, concurrency, and per-document cost limits from `.env.example`;
- expected corrected Markdown, mappings, operations, findings, tables, and images.

Read `docs/evaluation.md`, `docs/requirements.md`, and the contracts under `src/agentic_doc_correction/contracts/`.

## Workflow

1. Freeze the evaluation manifest: document hashes, prompt hash, schema version, profile/model ID, temperature, context limits, retry policy, pricing snapshot, and software revision. Refuse comparisons when these inputs differ unintentionally.
2. Run reviewed development fixtures for debugging and regression checks. Run independent public samples separately for generalization; never copy their expected answers back into prompts or fixture-specific heuristics.
3. Score structure: heading-level and parent/order accuracy, section boundary accuracy, numbering evidence, and page-furniture removal.
4. Score preservation: normalized visible-text equivalence after allowed formatting changes; exact recall for amounts, dates, units, clause IDs, cross-references, and critical entities; missing or invented content counts as failure.
5. Score mapping: source coverage, page correctness, bbox overlap or point containment, cross-page fragment retention, and explicit unresolved states. Section-level approximations must not be reported as exact mappings.
6. Score tables and images independently: table row/cell/value preservation, Markdown renderability, resolved image references, asset hashes, dimensions, and alt text. A repaired URI without the intended asset is not a pass.
7. Record usage as actual, estimated, partial, unavailable, local-zero, or application-cache reuse. Include input, cached input, uncached input, output, provider-specific reasoning tokens, retries, latency, and billing status.
8. Keep extraction and correction calls distinguishable by stage. Use the pricing snapshot effective for each call; never silently fill unknown rates. Local API spend is zero while hardware costs are explicitly excluded.
9. Compare models only with the same prompt contract, fixture set, schemas, validation policy, and budgets. Use a fixed seed/configuration where the provider supports it and report the actual run count.
10. Gate paid integration checks behind an explicit opt-in and both a call cap and cost cap. Default CI stays offline.

## Expected outputs

- a versioned evaluation manifest and results artifact per run;
- per-document and aggregate structure, preservation, mapping, table, image, validation, latency, retry, token, and cost results;
- a model/prompt comparison table with known unknowns;
- regression notes and unresolved external questions;
- no hidden model calls and no unapproved confidential data.

## Checks

```powershell
python tools/validate_fixture.py
python tools/validate_examples.py
python -m pytest tests/test_pricing.py tests/test_config.py
python -m pytest
```

Run `tools/integration_check.py` with `--profile`, `--max-calls`, and `--budget`. Hosted checks also require `--allow-paid` and sourced prices. Read the report under `artifacts/integration-checks/`. Default offline checks use mocked providers.

## Incomplete or ambiguous inputs

The client's evaluation corpus, Mistral EU deployment, real extraction metadata, image semantics, and database/export requirements are unresolved. Do not treat synthetic fixture success as evidence of production quality. If a provider rate, token count, or billing state is unavailable, report it as unknown instead of estimating without a labeled basis.