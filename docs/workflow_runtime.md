# Executable Visual Workflow & Harness Runtime

## Workflow JSON -> LangGraph Compilation
Visual workflows created on the frontend canvas are persisted as structured JSON (`nodes`, `edges`) and compiled directly into LangGraph `StateGraph` instances by `WorkflowCompilerService`:

- **Supported Node Types**: `start`, `agent`, `skill`, `rag_query`, `mcp_tool`, `condition`, `human_approval`, `parallel`, `end`.
- **Template I/O Mapping**: Node `input_mapping` values support `{{inputs.field}}` and `{{upstream_node_id.field}}` substitution.
- **Conditional Routing**: Safe eval-free expression evaluation (`==`, `!=`, `>=`, `<=`, `>`, `<`, `contains`, `in`).
- **Parallel Fan-Out & Fan-In**: Multiple outgoing edges execute via LangGraph state reducers (`_merge_dicts`) so concurrent branch outputs merge deterministically.
- **Human Approval Checkpoints**: `human_approval` nodes pause execution, persist a Harness checkpoint, expose a pending approval decision, and cleanly resume downstream nodes upon approval.
