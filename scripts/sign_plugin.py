#!/usr/bin/env python3
"""Sign or verify a DevStudio Marketplace plugin.json manifest using canonical SHA-256."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.marketplace.service import canonical_manifest_sha256


def main() -> int:
    parser = argparse.ArgumentParser(description="Sign or verify a DevStudio plugin.json manifest.")
    parser.add_argument("manifest", type=Path, help="Path to plugin.json or plugin directory")
    parser.add_argument("--verify", action="store_true", help="Verify signature_sha256 instead of writing it")
    args = parser.parse_args()

    manifest_path = args.manifest / "plugin.json" if args.manifest.is_dir() else args.manifest
    if not manifest_path.is_file():
        print(f"Error: manifest not found at {manifest_path}", file=sys.stderr)
        return 1

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    digest = canonical_manifest_sha256(data)

    if args.verify:
        declared = data.get("signature_sha256")
        if declared == digest:
            print(f"OK: signature_sha256 verified ({digest})")
            return 0
        print(f"MISMATCH: expected {digest}, found {declared}", file=sys.stderr)
        return 2

    data["signature_sha256"] = digest
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Signed {manifest_path} with signature_sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
