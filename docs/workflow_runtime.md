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

When a parallel step contains a human approval node, the runtime saves the merged output of previous steps and the full list of nodes waiting to run. It requests one approval at a time in definition order. Only after all approvals for that step are granted do the waiting branches run together. A rejection stops the run before any node in that step executes. This checkpoint also works after a worker restart. Older checkpoints without a saved list resume at the original approval node.

Back up the SQLite database before upgrading. On first startup the unique event index is created. If an older task has duplicate sequence numbers, its events are renumbered from 1 in sequence order, with insertion order breaking ties. Event IDs and payloads are preserved. Reload affected timelines. Historical decisions and artifacts still require manual review.

## Recovery and workflow snapshots

Workers serialize initialization with a lock beside the SQLite file. Run workers on a filesystem supporting OS file locks. A live execution holds its own lock. At startup an interrupted running task with no owner becomes failed and emits a terminal event. Business workflows can retry from the recorded node, including an interruption before the first checkpoint. Reports, completion events and final state commit together. Pending approvals remain pending. Custom workflows may have external side effects and require review before starting a new run.

New workflow runs store their definition and version. Editing or deleting the editable definition affects future runs. Pending instances can still finish from their snapshots. For legacy pending runs, migration can reconstruct a snapshot only from an unchanged version 1 definition. If the snapshot cannot be verified, approval stays pending and the reviewer may reject the run and start a new one.

When relocating a database, startup updates the built-in workspace, demo MCP command and managed skill paths. It preserves separately registered projects, skill enablement and grants.
