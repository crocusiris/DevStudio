# Skill Plugin Governance & Docker Sandbox

## Approval Identity Isolation
Skill execution approvals are keyed strictly by:

```text
approval_key = skill_code + ":" + agent_code
```

- `skill_console`: Interactive manual testing from the Skills Console.
- `workflow_runner`: Automated execution inside a compiled Visual Workflow.

Approving a skill for `skill_console` NEVER grants permission to `workflow_runner`.

## Prompt Skill vs Code Skill
- **Prompt Skill**: Installed from `SKILL.md` or `execution_type: "prompt"`. Only passes instructions and structured inputs to the LLM provider; no external code is ever executed.
- **Code Skill**: Carries an executable Python entrypoint. Subject to contract validation, permission risk grading (`safe`, `project-read`, `llm`, `workflow-write`, `network`, `filesystem`), dependency checks, and sandbox execution.

## Docker Sandbox Hardening (`DEV_AGENT_SKILL_SANDBOX=docker`)
When Docker mode is enabled, code skills execute in disposable containers with:
- `--rm` (auto-remove after run)
- `--network none` (zero network egress)
- `--read-only` (immutable root filesystem; skill package mounted `:ro`)
- `--cap-drop ALL` and `--security-opt no-new-privileges`
- `--memory`, `--cpus`, `--pids-limit`, and hard execution timeout
