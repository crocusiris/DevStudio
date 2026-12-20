# Contributing External Signed Plugins to DevStudio

DevStudio supports six governed resource pack types (`skill_pack`, `rag_pack`, `mcp_pack`, `prompt_pack`, `workflow_pack`, `benchmark_pack`) as well as zero-code `SKILL.md` Prompt Skills.

## Quickstart with `scripts/plugin_cli.py`

### 1. Scaffold a New Plugin
```bash
# Executable Python Code Skill pack
.venv/bin/python scripts/plugin_cli.py init ./my_plugin --code my_security_pack --pack-type skill_pack --execution code

# Zero-code Prompt Skill (SKILL.md)
.venv/bin/python scripts/plugin_cli.py init ./my_prompt_skill --code my_adr_reviewer --pack-type skill_pack --execution prompt
```

### 2. Validate Contracts & Permissions
```bash
.venv/bin/python scripts/plugin_cli.py validate ./my_plugin
```
Checks:
- `package_code` and `skill_code` naming (`^[a-z0-9][a-z0-9_-]{1,63}$`)
- Allowed permissions (`safe`, `project-read`, `llm`, `workflow-write`, `network`, `filesystem`) and computed risk grade
- JSON Schema contracts (`input_schema` and `output_schema`)
- Prompt Skills strictly forbid executable entrypoints

### 3. Run Bundled Test Cases Before Publishing
```bash
.venv/bin/python scripts/plugin_cli.py test ./my_plugin
```

### 4. Sign & Verify Canonical SHA-256 Manifest
```bash
.venv/bin/python scripts/plugin_cli.py sign ./my_plugin
.venv/bin/python scripts/plugin_cli.py verify ./my_plugin
```

### 5. Package for Distribution
```bash
.venv/bin/python scripts/plugin_cli.py pack ./my_plugin --out dist/my_security_pack-1.0.0.zip
```

## Included Reference Examples
- **Signed Code Skill Pack**: `docs/plugin_publishing_example/` (`external_diff_guard`)
- **Zero-Code Prompt Skill**: `docs/plugin_publishing_example/external_adr_reviewer/SKILL.md`

## Security & Approval Checklist
- Declare the minimal permission set required by your skill.
- Code Skills must read JSON input from `DEVSTUDIO_SKILL_INPUT` (or `stdin`) and emit a single valid JSON object to `stdout`, without network access or writes to the root filesystem (for Docker sandbox compatibility).
- Installing a package never auto-approves `workflow_runner`; every execution identity (`skill_console` vs `workflow_runner`) is explicitly governed by `skill_code:agent_code`.
