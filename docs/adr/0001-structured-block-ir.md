# ADR 0001: Structured Blocks as the Internal Representation

- Status: Accepted
- Date: 2026-11-28

## Context

Mistral extraction may return Markdown plus metadata whose exact format is not yet supplied. Raw Markdown alone cannot reliably attach page/bbox evidence to paragraphs, sections, tables, images, edits, or review selections.

## Decision

Use ordered typed `DocumentBlock` records as the internal source of truth for correction and review. Each block carries Markdown, a block type, optional heading level/image reference, one or more `SourceFragment` records, mapping precision, and content identity. `Section` records reference block IDs rather than copying block text.

The raw Markdown and raw extraction payload remain immutable artifacts and may be retained as debugging evidence. A parser/import adapter maps external extraction output into the structured block representation.

## Consequences

- Navigation and edit validation can use stable block identities.
- Multiple fragments and cross-page joins can be represented without losing provenance.
- The extractor adapter must normalise unknown external metadata into canonical fragments.
- The parser and its assumptions require validation against real Mistral samples before production use.