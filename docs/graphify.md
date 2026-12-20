# Graphify development setup

## Current status

The local `graphify` CLI was unavailable on 2026-11-29. Project-scoped installation and graph generation remain pending. `.graphifyrc` and `.graphifyignore` prepare a source-only index. Source search, imports, tests, and direct inspection provided dependency/change-impact analysis during implementation.

## Official setup

```powershell
uv tool install graphifyy
graphify install --project --platform codex
```

Review installer changes to `AGENTS.md`, project skills, and hooks before committing. Preserve existing project instructions and the four named development skills. These are the documented project-scoped Codex commands. [Official repository](https://github.com/Graphify-Labs/graphify)

## Build and refresh

```powershell
$env:GRAPHIFY_BACKEND = "none"
graphify extract . --code-only
graphify update .
graphify check-update .
```

The initial useful index includes `src/`, `tools/`, `apps/review/src/`, and code tests under `tests/`. Ignore document fixtures, media, prompts, generated contracts, config, dependencies, builds, secrets, and runtime artifacts. `GRAPHIFY_BACKEND=none` keeps the initial code analysis local. [CLI documentation](https://docs.graphify.com/open-source/configuration/cli)

Refresh after indexed source changes and inspect current source when using findings. `check-update` reports pending semantic re-extraction. Establish code-graph freshness by updating/rebuilding from the current checkout and recording its source revision or source-tree hash. [Official repository](https://github.com/Graphify-Labs/graphify)

## Generated outputs and impact analysis

`graphify-out/` is ignored by Git and regenerated locally. A shared graph snapshot remains a future team choice. The graph and report can contain source identifiers and must be reviewed before sharing.

Use graph queries or `graphify affected "SourceFragment" --depth 3` to investigate source dependencies. Verify each result by opening the current owning code and running relevant tests. Example investigations include the following.

- `SourceFragment` ownership flows through contracts, ingestion, correction, APIs, generated frontend contracts, and PDF overlays.
- Bounding-box changes affect page frames, alignment, fixture generation, coordinate conversion, and rotation/zoom tests.
- Paragraph joins are prepared/applied in `correction.py` and checked in `validation.py`, revision validators, and fixture/application tests.
- Section selection flows from `App.tsx` through saved section APIs to block fragments and `PdfPane.tsx`.

Broader document/media indexing can invoke model calls. Apply the same data classification, approved deployment, call/token/spend settings, and usage accounting before enabling it. Keep Graphify activity distinguishable from document extraction and correction. [Configuration documentation](https://docs.graphify.com/open-source/configuration/graphifyrc)
