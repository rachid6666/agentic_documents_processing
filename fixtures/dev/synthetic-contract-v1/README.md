# Synthetic Contract Fixture v1

This is a **synthetic, manually specified development fixture**, not a model output and not a
client document. Its expected Markdown, mappings, operations, and findings were authored to
exercise the foundation contracts.

Contents:

- `source.pdf` - generated two-page PDF with real page positions.
- `raw.md` - deliberately flawed extraction-like Markdown.
- `expected.md` - manually specified corrected Markdown.
- `raw.mapping.json` - raw revision, stable block IDs, and source fragments.
- `expected.mapping.json` - corrected revision with cross-page source mappings.
- `expected.operations.json` - applied structured operations and revision preconditions.
- `expected.findings.json` - expected validation findings against the raw revision.
- `assets/annex-a.png` - the image embedded in the PDF and referenced by the corrected Markdown.
- `manifest.json` - hashes and reproducibility metadata.

The fixture covers an incorrect heading hierarchy, repeated page furniture, a paragraph split
across pages, a section beginning mid-page, a Markdown table, and an image reference repair. Boxes
use canonical PDF points with a top-left origin and a zero-based page index.

Regenerate from the repository root with:

```powershell
python tools/generate_fixture.py
python tools/validate_fixture.py
```

The generator is `tools/generate_fixture.py`; the manual source specification is
`tools/fixture_content.py`. The manifest records the expectation origin as
`manually_specified_fixture_data`.
