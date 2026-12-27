"""Keep the test suite independent of the developer's model credentials."""
import os

# Set these before test collection, when importing app.main first caches Settings.
# Empty values also override credentials from the local .env file.
for provider in ("LLM", "OPENAI", "ANTHROPIC"):
    os.environ[f"DEVSTUDIO_{provider}_API_KEY"] = ""
    os.environ[f"DEVSTUDIO_{provider}_BASE_URL"] = ""
os.environ["DEVSTUDIO_EMBEDDING_API_KEY"] = ""
os.environ["DEVSTUDIO_LLM_PROVIDER"] = "openai"
os.environ["DEVSTUDIO_LLM_DEFAULT_MODEL"] = "local-heuristic-v1"
os.environ["DEVSTUDIO_LLM_FALLBACK_MODEL"] = "local-heuristic-v1"
