#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DATA="$(mktemp -d /tmp/devstudio-e2e-XXXXXX)"
export DEVSTUDIO_DB_PATH="$DATA/e2e.db"
export DEVSTUDIO_LLM_API_KEY=""
export DEVSTUDIO_OPENAI_API_KEY=""
export DEVSTUDIO_ANTHROPIC_API_KEY=""
export DEVSTUDIO_LLM_PROVIDER=openai
export DEVSTUDIO_LLM_BASE_URL=https://api.openai.com/v1
export DEVSTUDIO_LLM_DEFAULT_MODEL=local-heuristic-v1
export DEVSTUDIO_LLM_FALLBACK_MODEL=local-heuristic-v1
export DEVSTUDIO_EMBEDDING_API_KEY=""
export DEVSTUDIO_PGVECTOR_DSN=""
export DEVSTUDIO_SKILL_SANDBOX=local
export DEVSTUDIO_RAG_RERANKER=none
export PYTHONPATH="$ROOT"
cd "$ROOT"
PYTHON_BIN="${DEVSTUDIO_PYTHON:-python}"
if [ -z "${DEVSTUDIO_PYTHON:-}" ] && [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON_BIN="$ROOT/.venv/bin/python"
fi
exec "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port 18870
