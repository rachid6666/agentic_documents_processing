# Runtime prompts

The application explicitly loads `correction/v2/correct-document.md` through `PROMPT_CONFIG_PATH`. It appends the `AgentReply` JSON Schema and records the prompt ID, version, SHA-256, and model configuration with generated revisions and call records.

`correction/v1/correct-document.md` preserves the initial foundation proposal template. `correction/v2/correct-document.md` is the initial working-agent template using compact operations and bounded evidence requests. Both require quality evaluation before production use.

Repository coding instructions and development skills are described in `docs/instruction-layers.md`. Runtime document content remains data. Evaluate prompt changes against reviewed development fixtures and independent examples with fixed budgets.
