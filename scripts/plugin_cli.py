#!/usr/bin/env python3
"""DevStudio Plugin Contributor CLI: init, validate, test, sign, verify, and pack external plugins."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.marketplace.service import PACK_TYPES, MarketplaceService, canonical_manifest_sha256
from app.persistence.db import Database


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory).resolve()
    target.mkdir(parents=True, exist_ok=True)
    code = args.code
    pack_type = args.pack_type

    if args.execution == "prompt" and pack_type == "skill_pack":
        skill_md = target / "SKILL.md"
        skill_md.write_text(
            f"---\n"
            f"name: {args.name or code.replace('_', ' ').title()}\n"
            f"description: External prompt skill scaffolded with DevStudio plugin CLI.\n"
            f"author: {args.author}\n"
            f"version: 1.0.0\n"
            f"tags: [governance, prompt-skill]\n"
            f"---\n\n"
            f"# Instructions\n\n"
            f"Review the provided engineering context and list actionable architectural risks.\n",
            encoding="utf-8",
        )
        print(f"Initialized Prompt Skill (SKILL.md) at {skill_md}")
        return 0

    manifest: dict[str, Any] = {
        "package_code": code,
        "name": args.name or code.replace("_", " ").title(),
        "pack_type": pack_type,
        "version": "1.0.0",
        "author": args.author,
        "description": f"External DevStudio {pack_type} scaffolded by plugin_cli.py.",
        "source_url": f"local://{target}",
    }

    if pack_type == "skill_pack":
        skill_code = f"{code}_skill"
        manifest["skills"] = [
            {
                "skill_code": skill_code,
                "name": f"{manifest['name']} Skill",
                "description": "Executable code skill scaffold with schema contract & test cases.",
                "version": "1.0.0",
                "execution_type": "code",
                "permissions": ["safe", "project-read"],
                "entrypoint": "run.py",
                "input_schema": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                "output_schema": {
                    "type": "object",
                    "properties": {
                        "line_count": {"type": "integer"},
                        "word_count": {"type": "integer"},
                        "passed": {"type": "boolean"},
                    },
                    "required": ["line_count", "word_count", "passed"],
                },
                "test_cases": [
                    {
                        "name": "basic line and word count",
                        "inputs": {"text": "def hello():\n    return 42\n"},
                        "expected_keys": ["line_count", "word_count", "passed"],
                    }
                ],
            }
        ]
        (target / "run.py").write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n\n"
            "def main() -> None:\n"
            "    raw = os.environ.get('DEVSTUDIO_SKILL_INPUT') or sys.stdin.read() or '{}'\n"
            "    payload = json.loads(raw)\n"
            "    text = str(payload.get('text', ''))\n"
            "    lines = [ln for ln in text.splitlines() if ln.strip()]\n"
            "    words = text.split()\n"
            "    print(json.dumps({'line_count': len(lines), 'word_count': len(words), 'passed': len(lines) > 0}))\n\n"
            "if __name__ == '__main__':\n"
            "    main()\n",
            encoding="utf-8",
        )
    elif pack_type == "rag_pack":
        manifest["documents"] = [
            {
                "collection": f"{code}_docs",
                "source_path": "guide.md",
                "content": "# Engineering Standards\nDocument key service invariants and rollback procedures.",
                "allowed_principals": ["*"],
            }
        ]
    elif pack_type == "prompt_pack":
        manifest["prompts"] = [
            {
                "prompt_code": f"{code}_prompt",
                "agent_code": "reviewer",
                "system_prompt": "You are a specialized governance reviewer.",
                "user_template": "{{input}}",
                "notes": "Scaffolded prompt",
            }
        ]
    elif pack_type == "workflow_pack":
        manifest["workflows"] = [
            {
                "name": f"{manifest['name']} Workflow",
                "description": "Scaffolded workflow DAG",
                "definition": {
                    "nodes": [
                        {"id": "start", "type": "start", "label": "Start", "position": {"x": 60, "y": 140}, "config": {}},
                        {"id": "end", "type": "end", "label": "End", "position": {"x": 360, "y": 140}, "config": {}},
                    ],
                    "edges": [{"id": "e1", "source": "start", "target": "end", "label": "next"}],
                },
            }
        ]
    elif pack_type == "mcp_pack":
        manifest["servers"] = [
            {
                "name": f"{code}-mcp",
                "transport": "stdio",
                "command": "python3",
                "args": ["scripts/mcp_demo_server.py"],
                "description": "Scaffolded MCP server pack",
                "enabled": True,
            }
        ]
    elif pack_type == "benchmark_pack":
        manifest["gold_sets"] = [
            {
                "name": f"{code}_gold_1",
                "collection": "gold_chunking",
                "query": "governance standards",
                "expected_sources": [],
                "expected_keywords": ["governance"],
            }
        ]

    manifest["signature_sha256"] = canonical_manifest_sha256(manifest)
    manifest_path = target / "plugin.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (target / "README.md").write_text(
        f"# {manifest['name']}\n\nScaffolded with `scripts/plugin_cli.py`.\n\n"
        f"Verify signature:\n```bash\n.venv/bin/python scripts/plugin_cli.py verify {target}\n```\n",
        encoding="utf-8",
    )
    print(f"Initialized signed {pack_type} at {target} (sha256={manifest['signature_sha256'][:16]}...)")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    target = Path(args.path).resolve()
    with tempfile.TemporaryDirectory() as td:
        svc = MarketplaceService(db=Database(Path(td) / "cli.db"))
        preview = svc.preview_package("local", str(target))
    print(json.dumps(preview, ensure_ascii=False, indent=2))
    return 0 if preview.get("valid") else 2


def cmd_test(args: argparse.Namespace) -> int:
    target = Path(args.path).resolve()
    with tempfile.TemporaryDirectory() as td:
        svc = MarketplaceService(db=Database(Path(td) / "cli_test.db"))
        installed = svc.install_package("local", str(target), auto_approve_console=True)
        skill_codes = [
            r["skill_code"]
            for r in installed.get("installed_resources", [])
            if isinstance(r, dict) and r.get("skill_code")
        ]
        if not skill_codes:
            print(f"Installed {installed['package_code']} (no skills with bundled test cases).")
            return 0
        all_passed = True
        summary = []
        for sc in skill_codes:
            tr = svc.skill_registry.run_test_cases(sc)
            summary.append(tr)
            if not tr.get("passed"):
                all_passed = False
        print(json.dumps({"package_code": installed["package_code"], "test_runs": summary}, ensure_ascii=False, indent=2))
        return 0 if all_passed else 3


def cmd_sign(args: argparse.Namespace) -> int:
    target = Path(args.path).resolve()
    manifest_path = target / "plugin.json" if target.is_dir() else target
    if not manifest_path.is_file():
        print(f"Error: plugin.json not found at {manifest_path}", file=sys.stderr)
        return 1
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    digest = canonical_manifest_sha256(data)
    data["signature_sha256"] = digest
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Signed {manifest_path}: signature_sha256={digest}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    target = Path(args.path).resolve()
    manifest_path = target / "plugin.json" if target.is_dir() else target
    if not manifest_path.is_file():
        print(f"Error: plugin.json not found at {manifest_path}", file=sys.stderr)
        return 1
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = canonical_manifest_sha256(data)
    declared = data.get("signature_sha256")
    if declared == expected:
        print(f"VERIFIED: {manifest_path} ({expected})")
        return 0
    print(f"FAILED: expected {expected}, found {declared}", file=sys.stderr)
    return 2


def cmd_pack(args: argparse.Namespace) -> int:
    target = Path(args.path).resolve()
    if not target.is_dir():
        print("Error: pack requires a plugin directory", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        svc = MarketplaceService(db=Database(Path(td) / "pack.db"))
        preview = svc.preview_package("local", str(target))
    if not preview.get("valid"):
        print("Cannot pack invalid plugin:", preview.get("errors"), file=sys.stderr)
        return 2
    if not preview.get("signature_verified"):
        print("Cannot pack plugin with invalid signature_sha256; run `sign` first.", file=sys.stderr)
        return 2

    pkg_code = preview["manifest"]["package_code"]
    version = preview["manifest"].get("version", "1.0.0")
    out_path = Path(args.out).resolve() if args.out else target.parent / f"{pkg_code}-{version}.zip"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(target.rglob("*")):
            if file_path.is_file() and "__pycache__" not in file_path.parts:
                zf.write(file_path, arcname=file_path.relative_to(target).as_posix())
    archive_sha = hashlib.sha256(out_path.read_bytes()).hexdigest()
    print(json.dumps({"archive": str(out_path), "archive_sha256": archive_sha, "manifest_sha256": preview["manifest_sha256"]}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DevStudio external plugin contributor & signing CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Scaffold a new signed DevStudio plugin package")
    p_init.add_argument("directory", help="Target directory for new plugin")
    p_init.add_argument("--code", required=True, help="Unique package_code (^[a-z0-9][a-z0-9_-]{1,63}$)")
    p_init.add_argument("--name", default="", help="Human-readable package name")
    p_init.add_argument("--author", default="Community Contributor", help="Author name")
    p_init.add_argument("--pack-type", default="skill_pack", choices=PACK_TYPES)
    p_init.add_argument("--execution", default="code", choices=["code", "prompt"])
    p_init.set_defaults(func=cmd_init)

    p_val = sub.add_parser("validate", help="Validate plugin manifest, contracts, risk & SHA-256 signature")
    p_val.add_argument("path", help="Plugin directory or plugin.json / SKILL.md path")
    p_val.set_defaults(func=cmd_validate)

    p_test = sub.add_parser("test", help="Install plugin into an ephemeral DB and run bundled skill test cases")
    p_test.add_argument("path", help="Plugin directory or plugin.json path")
    p_test.set_defaults(func=cmd_test)

    p_sign = sub.add_parser("sign", help="Compute and write canonical signature_sha256 into plugin.json")
    p_sign.add_argument("path", help="Plugin directory or plugin.json path")
    p_sign.set_defaults(func=cmd_sign)

    p_ver = sub.add_parser("verify", help="Verify signature_sha256 integrity of plugin.json")
    p_ver.add_argument("path", help="Plugin directory or plugin.json path")
    p_ver.set_defaults(func=cmd_verify)

    p_pack = sub.add_parser("pack", help="Validate, verify signature, and package plugin into a distributable .zip")
    p_pack.add_argument("path", help="Plugin directory")
    p_pack.add_argument("--out", default="", help="Output .zip file path")
    p_pack.set_defaults(func=cmd_pack)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
