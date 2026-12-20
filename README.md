# Agentic document correction

Correct infrastructure-contract Markdown while reviewing every section and paragraph against its original PDF.

Upload an original PDF to queue local Docling Markdown extraction. The application then aligns source fragments, supports deterministic or model-planned structural correction, records validation and usage, and exports a portable Markdown bundle. A manually specified two-page synthetic fixture opens without credentials.

## Run with Docker

```powershell
docker compose -p document-correction up -d --build
```

Open [the review workspace](http://localhost:5173) and [the API documentation](http://localhost:8000/docs). Compose runs PostgreSQL, Redis, FastAPI, an RQ worker, and Vite. It binds the UI/API to localhost and stores database/artifact data in named volumes. Initial dependency downloads require internet access.

Choose a section, then click a paragraph. The PDF highlights its persisted source regions. The joined payment paragraph exposes both pages. Use **Import document**, select your PDF, and choose **Upload and extract**. The title defaults to the filename. Install local extraction with `python -m pip install ".[local]"`. Docling downloads model weights on first use. OpenAI GPT-5.4 mini is the default correction profile. Set `OPENAI_API_KEY` in the backend `.env` before running model correction. When Markdown is ready, select a correction model and run correction. Existing Markdown, source JSON, and image ZIP files are available under the optional existing-extraction disclosure. Use **Full document** for content before the first heading or documents without headings.

**Deterministic baseline** exercises correction without a model. **Model correction** uses the selected configured profile. **PDF extraction** runs the configured extractor, with Docling selected by default. Expand **Processing & usage** for call, stage, retry, and billing history. Export downloads one Markdown file, mappings, image assets, edits/validation, and costs.

## Configure models

Copy `.env.example` to `.env` before starting the backend or Compose. Provider credentials stay on the backend.

| Profile | Use | Configuration |
| --- | --- | --- |
| `openai` | Default OpenAI GPT-5.4 mini correction | Set `OPENAI_API_KEY`. The example config supplies the standard endpoint, model, and USD pricing. |
| `qwen_local` | Local Qwen3 4B | Install Ollama and run `ollama pull qwen3:4b`. Compose reaches the host through `host.docker.internal`. |
| `deepseek_public` | Public-document experiments | Set DeepSeek key, endpoint, model ID, and a dated pricing entry. |

The OpenAI rate snapshot uses standard USD pricing. Match `DOCUMENT_BUDGET_CURRENCY=USD` to this snapshot. Other hosted models require sourced rates for their exact model ID. The standard OpenAI profile accepts public and internal documents. Confidential documents require an EU or local profile under the repository's existing policy. Local API spend is zero, with hardware and electricity excluded. See [development setup](docs/development.md) and [evaluation and accounting](docs/evaluation.md).

## Local development

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements.lock
npm ci
python -m uvicorn agentic_doc_correction.api:app --app-dir src --reload
```

In a second terminal run `npm run dev`. This quickstart uses SQLite and an in-process background executor. Compose provides the PostgreSQL/RQ environment. The review UI uses the same APIs in both modes.

## Verification and project guidance

[Development commands](docs/development.md) cover Python checks, schema/fixture regeneration, TypeScript, browser tests, and bounded live integrations. [AGENTS.md](AGENTS.md) gives repository agents the actual file map and invariants. Four repository skills describe recurring pipeline, mapping, UI, and evaluation work.

Read [requirements](docs/requirements.md), [architecture](docs/architecture.md), [source mapping](docs/source-mapping.md), [milestones and external inputs](docs/milestones.md), [instruction loading](docs/instruction-layers.md), [Graphify setup](docs/graphify.md), and [decision records](docs/adr/README.md).

## Current integration boundaries

The local Qwen adapter has been exercised with real Ollama requests. OpenAI has offline gateway, workflow, accounting, and browser coverage. Its live integration requires a backend API key and a bounded paid check. The client extraction payload, image semantics, database schema, and export contract remain external inputs. Current exports are a documented project default.

Automatic preservation checks detect supported structural/content regressions and leave uncertain results visible. Contractual semantic review remains a human responsibility. The deployment is a single workspace with an optional shared access token and initial SQL schema creation. Multi-user authorization and database migrations are subsequent deployment work.
