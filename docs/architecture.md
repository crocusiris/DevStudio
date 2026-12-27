# DevStudio Architecture Guide

## Overview
DevStudio is an open-source multi-agent engineering governance workbench built around three cohesive workflows sharing a single runtime, knowledge base, and memory plane:

1. **PR Change Risk Review (`pr_review`)**: Diff parsing, call-chain impact tracing, static rule checks, test gap detection, RAG standard lookup, policy-gated human sign-off, and auditable report generation.
2. **Project Onboarding & Architecture Learning (`onboarding`)**: Static repository topology scan, module handbook, phased learning plan, and interactive coaching grounded in RAG + active team memories.
3. **Architecture & Tech Debt Governance (`architecture_governance`)**: Module dependency graph & cycle detection, coupling/fan-in metrics, hotspot detection, team standard compliance checks, and prioritized governance action items.

## Layered Architecture
- **Presentation (`web/`)**: React + TypeScript + Vite workbench with a collapsible sidebar, workflow illustrations, violet controls, `Ctrl/Cmd + K` quick navigation, task event history, interactive visual Workflow canvas, and capability consoles.
- **API Layer (`app/api/`)**: FastAPI REST + SSE routes backed by a unified `ServiceContainer`.
- **Orchestration (`app/graphs/`)**:
  - `MultiAgentOrchestrator`: LangGraph executes a validated, task-specific plan. Workers pass evidence and opinions downstream. The supervisor can send a question back to one worker for a second round before policy enforcement and reporting. See [agent collaboration](agent-collaboration.md).
  - `WorkflowCompilerService`: Compiles visual Workflow JSON directly into executable LangGraph `StateGraph` instances supporting parallel branches, conditional edges, template I/O mapping (`{{node.field}}`), Skill nodes (`workflow_runner`), MCP nodes, and node-level human approval gates.
- **Harness Runtime (`app/harness/`)**: Persistent task context, append-only event timeline, artifact storage, policy engine, checkpointing, human approval pause/resume, and node retry.
- **Providers & Governance (`app/providers/`, `app/skills/`, `app/marketplace/`, `app/agents/memory_agent.py`)**:
  - **LLM Provider**: OpenAI Chat Completions and Anthropic Messages adapters, prompt versioning, per-agent model routing, fallback chains, A/B testing, token/cost traces.
  - **RAG Provider**: Type-aware `tiktoken` chunking, incremental content-hash versioning, document-level ACL, BM25 + semantic/pgvector RRF hybrid search, optional LLM reranker with automatic RRF fallback, and Chunk Gold Set evaluation.
  - **Controlled Memory**: Candidate extraction, quality scoring, conflict detection/supersede, human confirmation, scope isolation (`user`/`project`/`team`), and 90-day preference expiration with preserved audit history.
  - **Skills & Marketplace**: Contract validation, permission risk grading, strict `skill_code + agent_code` approval isolation, version rollback, dependency checks, bundled test runner, `SKILL.md` prompt conversion, and hardened Docker sandbox for code skills.
  - **MCP Provider**: Real stdio JSON-RPC 2.0 and HTTP MCP server discovery, tool approval gating, and invocation trace logs.
