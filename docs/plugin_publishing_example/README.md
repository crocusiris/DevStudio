# External Signed Plugin Publishing Example

This directory shows how to package, sign, preview, and install an external DevStudio `skill_pack`.

## 1. Sign `plugin.json`
```bash
.venv/bin/python scripts/sign_plugin.py docs/plugin_publishing_example/plugin.json
```

## 2. Verify Signature
```bash
.venv/bin/python scripts/sign_plugin.py --verify docs/plugin_publishing_example/plugin.json
```

## 3. Preview & Install in DevStudio Marketplace
In the DevStudio Marketplace UI (or via `/api/marketplace/preview` and `/api/marketplace/install`):
- `source_type`: `"local"`
- `source`: `"/home/Projects/DevStudio/docs/plugin_publishing_example"`

After installation, explicitly approve `external_diff_guard_scan` under `skill_console` for manual console tests, or under `workflow_runner` for visual Workflow execution.
