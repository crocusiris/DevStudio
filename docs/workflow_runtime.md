# Executable Visual Workflow & Harness Runtime

## Workflow JSON -> LangGraph Compilation
Visual workflows created on the frontend canvas are persisted as structured JSON (`nodes`, `edges`) and compiled directly into LangGraph `StateGraph` instances by `WorkflowCompilerService`:

- **Supported Node Types**: `start`, `agent`, `skill`, `rag_query`, `mcp_tool`, `condition`, `human_approval`, `parallel`, `end`.
- **Template I/O Mapping**: Node `input_mapping` values support `{{inputs.field}}` and `{{upstream_node_id.field}}` substitution.
- **Conditional Routing**: Safe eval-free expression evaluation (`==`, `!=`, `>=`, `<=`, `>`, `<`, `contains`, `in`).
- **Parallel Fan-Out & Fan-In**: Multiple outgoing edges execute via LangGraph state reducers (`_merge_dicts`) so concurrent branch outputs merge deterministically.
- **Human Approval Checkpoints**: `human_approval` nodes pause execution, persist a Harness checkpoint, expose a pending approval decision, and cleanly resume downstream nodes upon approval.

## Approval and event consistency

Each pending approval can be decided once. SQLite serializes decisions across workers and commits the task state and audit events together. Clients should send the approval ID displayed during review, especially for workflows with multiple approval nodes.

Back up the SQLite database before upgrading. On first startup the unique event index is created. If an older task has duplicate sequence numbers, its events are renumbered from 1 in sequence order, with insertion order breaking ties. Event IDs and payloads are preserved. Reload affected timelines. Historical decisions and artifacts still require manual review.
