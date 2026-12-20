# Development and verification

## Install and run

Use Python 3.11-3.14 and Node 22.12+ or 24. The verified environment uses Python 3.13 and Node 24. Run from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements.lock
npm ci
Copy-Item .env.example .env
python -m uvicorn agentic_doc_correction.api:app --app-dir src --reload
```

Run `npm run dev` in another terminal and open `http://localhost:5173`. FastAPI serves `/api` on port 8000. Vite proxies API requests and bundles local fonts and the PDF worker.

For PostgreSQL/RQ, run Docker Desktop and `docker compose -p document-correction up -d --build`. Inspect `docker compose -p document-correction ps` and `docker compose -p document-correction logs --tail 80 api worker`. Stop with `docker compose -p document-correction down`. Named volumes preserve documents, jobs, and artifacts. The Compose PostgreSQL password is a documented local-development default.

Compose reaches host Ollama through `host.docker.internal`. Native development uses `OLLAMA_BASE_URL=http://127.0.0.1:11434`. Install the model with `ollama pull qwen3:4b`. Provider profiles, allowlists, limits, and pricing are in `config/` with environment overrides documented in `.env.example`.

Set `APP_ACCESS_TOKEN` for shared-workspace access. The UI stores this workspace token in session storage. Provider keys stay in backend environment variables. Per-user/tenant authorization remains deployment work.

## OpenAI correction

OpenAI GPT-5.4 mini is the default model. Set `OPENAI_API_KEY` in the backend `.env`. The example settings use `MODEL_PROFILE=openai`, `OPENAI_API_BASE_URL=https://api.openai.com/v1`, `OPENAI_MODEL_ID=gpt-5.4-mini`, and `OPENAI_REASONING_EFFORT=none`.

The shared HTTP adapter uses Chat Completions with JSON-object output, `max_completion_tokens`, standard service tier, and `store=false`. The graph validates replies against `AgentReply` and the deterministic edit validators. Cached-input and reasoning usage follow provider-reported counts. The included pricing snapshot records standard USD rates sourced on December 20, 2026. Set `DOCUMENT_BUDGET_CURRENCY=USD` for these rates. Switching currencies requires reconciliation of any existing nonzero document charges or reservations.

Changing `OPENAI_MODEL_ID` requires a matching sourced pricing entry. Configure reasoning effort for that model. The standard profile accepts public and internal documents and declares unspecified residency. Confidential documents follow the existing EU/local policy. An EU deployment needs a matching account/project, endpoint allowlist, and regional pricing. OpenAI documents a regional pricing uplift. [Model documentation](https://developers.openai.com/api/docs/models/gpt-5.4-mini), [data residency](https://developers.openai.com/api/docs/guides/data-residency)

## PDF upload and Markdown creation

The normal upload flow requires the PDF. The review interface submits `extract_markdown=true` to `POST /api/documents` and displays the queued extraction job. Docling creates a new raw Markdown revision locally while preserving the original PDF. Existing Markdown can be supplied through the optional advanced import fields.

API clients can omit `extract_markdown` to store a PDF for later extraction. Supplying Markdown reuses that extraction. Repeated pending submissions share one extraction job, and a completed extraction is reused. Export becomes available after Markdown exists.

For native development install `python -m pip install ".[local]"`. Docker uses `requirements-local.lock`, a hash-locked Linux/Python 3.13 CPU build. Regenerate it with `uv pip compile pyproject.toml --extra local --python-platform x86_64-manylinux_2_28 --python-version 3.13 --torch-backend cpu --generate-hashes --constraint requirements.lock --output-file requirements-local.lock`. `EXTRACTION_BACKEND=docling` is the default. Docling downloads model weights on first use, then processes documents locally. Qwen correction uses the existing `qwen_local` profile and bounded 8K context. Original Docling JSON is retained in the extraction artifact. PDF-text alignment supplies source locations, with unresolved locations retained explicitly for scans.

`GET /api/config` returns `extraction_setup.ready` and a list of setup issues for the configured extractor. The upload dialog and failed extraction display these issues together. This offline check verifies the Docling installation for the default local path. Correction starts through **Run correction** after extraction completes.

With `EXTRACTION_BACKEND=docling`, **Resume run** processes older failed Mistral extraction jobs locally. Restart the backend after changing environment settings, refresh the review page, and resume the saved run. Compose reads the configuration after recreating its backend services.

```powershell
docker compose -p document-correction up -d --build api worker review
```

The native development server needs a restart after environment changes. Setup failures occur before provider dispatch and produce zero model-call ledger entries.

## Offline checks

```powershell
python tools/generate_contracts.py --check
python tools/generate_fixture.py --check
python tools/validate_skills.py
python tools/validate_fixture.py
python tools/validate_examples.py
python -m compileall -q src tools tests
python -m ruff check .
python -m ruff format --check .
python -m mypy src tools tests
python -m pytest
npm run typecheck
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

Python tests reject external HTTP transports while permitting explicit mock transports and in-process API tests. Browser tests start isolated SQLite/FastAPI and Vite instances on ports 8001/5174 and use the synthetic fixture. They cover cross-page selection, zoom/rotation, table/image rendering, search, resizing, import, and export. Browsers and dependencies require installation downloads. Default verification makes zero paid model calls.

CI runs these deterministic checks in `.github/workflows/foundation-checks.yml`. Live provider checks are an explicit separate step.

## Regenerate contracts and fixtures

```powershell
python tools/generate_contracts.py
python tools/generate_fixture.py
python tools/validate_fixture.py
```

Canonical definitions live in `src/agentic_doc_correction/contracts/`. The generator emits JSON Schema, TypeScript serialization contracts, and a hash manifest. Decimal outputs serialize as strings. Domain types are generated independently of API wrapper types.

The fixture's source specification and expected results are manually authored in `tools/fixture_content.py` and `tools/generate_fixture.py`. ReportLab emits a deterministic text-bearing PDF with standard fonts. Uncompressed PNG encoding avoids platform-specific zlib output differences. Independent PDF text/image-box checks verify declared positions. Review changed expectations deliberately and commit generated outputs with their sources.

## Live integrations

```powershell
python tools/integration_check.py --profile qwen_local --max-calls 4 --budget 0
python tools/integration_check.py --profile openai --allow-paid --max-calls 4 --budget 0.10
python tools/integration_check.py --profile deepseek_public --allow-paid --max-calls 4 --budget 0.10
```

Hosted commands require a key, approved endpoint/model, a known sourced pricing snapshot in the matching budget currency, and `--allow-paid`. They use the public synthetic fixture in an isolated run database/artifact directory. Currency conversion is explicit external work. Unknown prices prevent budgeted hosted calls.

Reports under `artifacts/integration-checks/` include exact run configuration, prompt hash, actual tokens, cached usage, retries, validation outcome, latency, and cost. Runtime artifacts stay outside Git. Real local Qwen was exercised during implementation. Hosted chat/OCR credentials were unavailable and their live behavior remains unverified.

## Dependencies and maintenance

`requirements.lock` hash-locks Python dependencies for supported environments. `package-lock.json` locks the npm workspace. After an intentional Python dependency change, use a separately installed `uv` to run `uv pip compile pyproject.toml --extra dev --universal --generate-hashes --output-file requirements.lock`, reinstall with `--require-hashes`, and rerun checks. `uv` is a lock-maintenance tool.

The API database currently uses initial schema creation. Introduce reviewed migrations before persisting schema changes in a shared deployment. Existing input artifacts remain immutable throughout migrations and correction work.
