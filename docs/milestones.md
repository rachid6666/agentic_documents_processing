# Milestones and external inputs

## Requested implementation order

1. Load the reviewed fixture and display its section tree. Implemented in the seeded workspace.
2. Navigate section and paragraph IDs to PDF sources. Implemented with persisted mappings, multiple fragments, and zoom/rotation tests.
3. Apply deterministic structured edits and export Markdown. Implemented with immutable revisions, audited operations, and ZIP output.
4. Connect one model to the bounded correction workflow. Implemented and exercised with local Qwen3 4B through Ollama. Hosted adapters use the same graph interface.
5. Record usage, cost, and validation results. Implemented with pending/final records, reservations, retries, cache provenance, and review findings.
6. Compare OpenAI, local Qwen, and DeepSeek using the same evaluation contracts. OpenAI is the default correction provider. Configuration and bounded integration commands exist. Independent samples and a comparative quality study remain pending.

## Next milestone

Validate one client-provided extraction package end to end. Confirm the actual OCR metadata and image format, map it to the canonical contracts, and review section/paragraph alignment against the PDF. Then run the same independently reviewed evaluation cases through the three model profiles with sourced rates and fixed budgets.

## Required external inputs

| Input | Consequence |
| --- | --- |
| Real original PDF, raw Markdown, complete extraction JSON | Confirm page/coordinate conventions, tables, text order, and source IDs |
| Existing image payload/asset representation | Confirm placeholder syntax, identifiers, base64/files, and portable export references |
| Client database and document graph schema | Design an adapter/migration for the client's system |
| Required Markdown/export specification | Confirm anchors, numbering, filenames, reports, and asset paths |
| OpenAI API key and deployment details | Verify correction availability and billing, and confirm EU residency when required for confidential documents |
| Approved dated pricing and billing currency | Populate explicit rate variants and permit bounded hosted integrations |
| Reviewed independent public/client samples | Establish measurable preservation, structure, mapping, and quality thresholds |
| Access/authorization requirements and deployment limits | Extend the single-workspace review model and introduce production migrations |

## Recorded provisional decisions

Structured blocks, validated edits, versioned source mappings, the shared gateway/ledger, and bounded context are accepted project architecture defaults recorded in `docs/adr/`. The supported official OCR shape is provisional for the client. Local filesystem artifacts, the ZIP layout, Markdown parser coverage, shared-token authorization, and initial SQL schema creation are reversible implementation choices.

General split/section-move operations, a dedicated global-outline model stage, advanced scanned/rotated OCR alignment, a provider billing-reconciliation UI, production identity, and long-document performance thresholds need subsequent implementation or evaluation.
