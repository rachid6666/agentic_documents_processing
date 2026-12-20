# Evaluation and cost accounting

## Reviewed fixtures and independent samples

`fixtures/dev/synthetic-contract-v1/` contains manually specified development expectations. Use it for implementation, debugging, and regression gates. `fixtures/eval/` reserves independent public/client-approved examples with frozen annotations.

Each independent sample needs source/approval information, PDF and extraction hashes, expected Markdown/mapping hashes, image hashes, reviewer role, review date, and split assignment. Where redistribution is restricted, commit an acquisition manifest and keep the document in approved storage. Keep independent expected answers out of prompts and fixture-specific heuristics.

## Evaluation measures

| Dimension | Measures |
| --- | --- |
| Structure | Heading levels, parent/order correctness, section boundaries, numbering evidence, furniture removal |
| Content | Visible-text preservation, critical amounts/dates/units/clause IDs/cross-references, missing/added words |
| Mapping | Page correctness, fragment coverage, bbox overlap/containment, cross-page retention, honest unresolved states |
| Operations | Schema/evidence validity, revision rejection, replay, repair attempts |
| Tables | Row/cell values, Markdown rendering, numeric preservation |
| Images | Asset hash, resolution, alt text, position/source association, portable reference |
| Performance and spend | Actual tokens, cache split, reasoning semantics, retries, latency, reservations, billed/unknown cost |

The offline suite implements focused contract, fixture, edit, mapping, preservation, usage, and navigation checks. Aggregate corpus scoring and client acceptance thresholds remain the next evaluation milestone. Automatic checks cover supported structural and lexical invariants. Human review establishes contractual semantic correctness.

## Reproducible comparisons

Freeze document/extraction/asset hashes, schema version, prompt ID/version/hash, software revision, model ID, endpoint/deployment, temperature, context/output budgets, retry/repair policy, and pricing snapshot. Record omitted context and the byte-based fallback token-estimation method. Reasoning is disabled for the current bounded text profiles. Compare development fixtures separately from independent samples.

Use `tools/integration_check.py --profile qwen_local --max-calls 4 --budget 0` for a bounded local smoke run. Hosted profiles additionally require `--allow-paid`, credentials, approved routing, and dated rates. Reports are stored under `artifacts/integration-checks/`. An independent corpus comparison runner remains future work.

## Pricing and usage contracts

`config/pricing.yaml` uses version `1.0.0`. Each exact provider/model entry declares known, unknown, or local-zero status. Known rates include currency, source, effective date, token rates, optional cached/reasoning rates, optional OCR `per_page`, `variant_id`, and optional UTC validity interval. Multiple variants use disjoint explicit intervals. Holiday/time-of-day schedules must be supplied as approved intervals. Missing prices remain unknown.

`ModelCallRecord` stores the run/document/revision/window, stage, profile/model/endpoint label, prompt/configuration, request ID, timestamps/latency, retry and repair counts, usage, pricing snapshot, cost/billing, cache provenance, validation outcome, and raw usage metadata. Money uses Decimal and serializes as strings.

Cached plus uncached input must equal total input when all are supplied. Reasoning tokens declare whether they are included in output, separately billed, or unreported. Included reasoning is counted once. Missing cache splits with differing rates produce unknown costs. Extraction page billing stays separate from correction token billing.

Every dispatched request gets a pending record and an estimated reservation. Final provider usage reconciles that reservation. Failed or interrupted requests can retain unknown billing and reservations. Completed application-cache reuse records its source call and zero additional API spend. Local Ollama records actual reported tokens/latency with zero API spend and excludes hardware/electricity.

The document budget includes all runs and in-flight reservations. PostgreSQL advisory/row locks serialize provider slot and spend decisions. Call caps also bound local-zero runs. Pricing and budget currencies must match. Billing reconciliation for interrupted remote calls currently requires an operator's verified provider information and database administration.

## Provider references

The adapters were checked against official API documentation. Client payload/deployment compatibility still requires real credentials and samples.

- DeepSeek chat uses a configured model, JSON-object responses, and disabled thinking. The adapter records provider-default temperature. Cached-input accounting follows reported usage. Source pricing describes time-dependent variants, so rates remain configurable. [Chat API](https://api-docs.deepseek.com/api/create-chat-completion/), [pricing](https://api-docs.deepseek.com/quick_start/pricing/)
- Ollama chat uses non-streaming JSON Schema output, explicit `num_ctx`/`num_predict`, and disabled thinking. Usage preserves prompt, cached-prompt, and output counts when supplied. [Chat API](https://docs.ollama.com/api/chat)
- OpenAI correction uses Chat Completions JSON-object output, `max_completion_tokens`, configured reasoning effort, standard service tier, and `store=false`. Prompt cache counts and included reasoning tokens use the shared usage ledger. The default GPT-5.4 mini profile uses a dated standard USD rate snapshot. [Chat API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create), [model and pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini)
- Mistral chat uses JSON-object responses. EU routing requires explicit regional deployment configuration. [Chat API](https://docs.mistral.ai/api/endpoint/chat), [regional inference](https://docs.mistral.ai/inference/regional-inference)
- Mistral OCR uses data-URL PDF input, block coordinates, raster page dimensions, image payloads, and page-usage accounting. The client's exact metadata/image format remains provisional. [OCR guide](https://docs.mistral.ai/studio/document-processing/basic-ocr), [OCR API](https://docs.mistral.ai/api/endpoint/ocr)
