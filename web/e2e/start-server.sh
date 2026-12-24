#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DATA="$(mktemp -d /tmp/devstudio-e2e-XXXXXX)"
export DEVSTUDIO_DB_PATH="$DATA/e2e.db"
export DEVSTUDIO_LLM_API_KEY=""
export DEVSTUDIO_EMBEDDING_API_KEY=""
export DEVSTUDIO_PGVECTOR_DSN=""
export DEVSTUDIO_SKILL_SANDBOX=local
export DEVSTUDIO_RAG_RERANKER=none
export PYTHONPATH="$ROOT"
cd "$ROOT"
PYTHON_BIN="${DEVSTUDIO_PYTHON:-python}"
if [ -x /tmp/devstudio-1222-env/bin/python ]; then
  PYTHON_BIN=/tmp/devstudio-1222-env/bin/python
fi
exec "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port 18870
