# Independent evaluation samples

Place public or client-approved evaluation samples here with their own manifests.
Keep tuning and implementation examples in `fixtures/dev/`.

For each sample, record the source URL, licence or client approval, acquisition
date, immutable PDF and extraction hashes, manually reviewed expected Markdown,
source mappings, reviewer role, review date, and split assignment. Record asset
hashes for every image. Where redistribution is restricted, commit the manifest
and acquisition instructions and store the document outside Git.

Before accepting a sample, validate its payloads against `schemas/generated/` and
the canonical Pydantic models. Review paragraphs, contractual entities, tables,
images, page labels, coordinates, and ambiguous alignments against the PDF.
Mark unreviewed annotations explicitly.

Freeze an independent sample before a model comparison. Record any later review
corrections as a new sample version. Evaluate the same frozen version across
DeepSeek, local Qwen, and Mistral with the procedure in `docs/evaluation.md`.

Corpus acquisition and client acceptance thresholds are pending external inputs.
