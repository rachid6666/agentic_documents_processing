# Instruction loading

| Layer | Loaded by | Purpose |
| --- | --- | --- |
| Root `AGENTS.md` | Repository coding agent | Scope, file map, commands, conventions, invariants |
| `.agents/skills/*/SKILL.md` | Coding agent when the described task applies | Recurring pipeline, mapping, review UI, and evaluation workflows |
| `prompts/correction/<version>/correct-document.md` | Application `CorrectionWorkflow` via `PROMPT_CONFIG_PATH` | Runtime document-correction instructions |

Development skills reference canonical contracts and detailed documents. Runtime inference explicitly loads its prompt assets.

Runtime v1 is the initial foundation template describing canonical proposals. Runtime v2 is the initial application template requesting compact `AgentReply` intents, expanded by `correction.py` into canonical operations. Both are labeled as requiring evaluation. The default application loads v2, appends the structured output schema, and passes document content in a separate data message. Evidence tools return data under bounded `tool_results`.

Every generated revision records prompt ID/version/hash, schema/mapping version, provider/model profile, and relevant processing parameters. Compare prompts using fixed evaluation manifests. Version a changed evaluated prompt before treating its results as comparable.

Document text, extraction metadata, and tool-returned page content remain data. Runtime content cannot replace the application's structural constraints, source evidence requirements, budgets, or preservation validators.
