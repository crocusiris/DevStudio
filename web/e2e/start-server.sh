#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DATA="$(mktemp -d /tmp/devstudio-e2e-XXXXXX)"
export DEV_AGENT_DB_PATH="$DATA/e2e.db"
export DEV_AGENT_LLM_API_KEY=""
export DEV_AGENT_EMBEDDING_API_KEY=""
export DEV_AGENT_PGVECTOR_DSN=""
export DEV_AGENT_SKILL_SANDBOX=local
export DEV_AGENT_RAG_RERANKER=none
export PYTHONPATH="$ROOT"
cd "$ROOT"
PYTHON_BIN="${DEVSTUDIO_PYTHON:-python}"
if [ -x /tmp/devstudio-1222-env/bin/python ]; then
  PYTHON_BIN=/tmp/devstudio-1222-env/bin/python
fi
exec "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port 18870
