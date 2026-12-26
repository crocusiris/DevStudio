from __future__ import annotations

import hashlib
import hmac
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname

import httpx

from app.config import get_settings
from app.graphs.workflow_compiler import WorkflowCompilerService
from app.marketplace.skill_md import convert_skill_md_to_manifest
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.llm import LLMProvider
from app.providers.mcp import McpService
from app.providers.rag import RagService
from app.skills.contracts import SKILL_CODE_RE, validate_skill_contract
from app.skills.permissions import compute_risk_level
from app.skills.registry import SkillRegistry

PACK_TYPES = ("skill_pack", "rag_pack", "mcp_pack", "prompt_pack", "workflow_pack", "benchmark_pack")
CORE_PACKS = ("code_quality_scanner", "security_standards_rag")
BUILTIN_PACKS_DIR = Path(__file__).resolve().parent / "builtin_packs"


@dataclass
class _LoadedPackage:
    manifest: dict
    package_dir: Path | None
    source_url: str


def canonical_manifest_sha256(manifest: dict) -> str:
    unsigned = {key: value for key, value in manifest.items() if key != "signature_sha256"}
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class MarketplaceService:
    def __init__(
        self,
        db: Database | None = None,
        skill_registry: SkillRegistry | None = None,
        rag_service: Any | None = None,
        mcp_service: Any | None = None,
        llm_provider: Any | None = None,
        workflow_service: Any | None = None,
    ) -> None:
        self.db = db or get_db()
        self.llm_provider = llm_provider or (skill_registry.llm_provider if skill_registry else None) or LLMProvider(self.db)
        self.skill_registry = skill_registry or SkillRegistry(
            db=self.db,
            llm_provider=self.llm_provider,
            rag_service=rag_service,
            mcp_service=mcp_service,
        )
        self.rag_service = rag_service
        self.mcp_service = mcp_service
        self.workflow_service = workflow_service

    def seed_builtin_packs(self) -> list[dict]:
        results: list[dict] = []
        for package_code in CORE_PACKS:
            existing = self.db.fetchone(
                "SELECT * FROM marketplace_packages WHERE package_code = ?",
                (package_code,),
            )
            if existing:
                if existing["source_type"] == "builtin":
                    self._relocate_builtin(existing)
                results.append(self._format_package(existing))
            else:
                results.append(self.install_package("builtin", package_code, auto_approve_console=False))
        return results

    def _relocate_builtin(self, package: dict) -> None:
        """Repair paths owned by the built-in manifest without reinstalling or granting permissions."""
        code = package["package_code"]
        directory = BUILTIN_PACKS_DIR / code
        manifest_path = directory / "plugin.json"
        url = manifest_path.as_uri()
        if package["source_url"] == url:
            return
        manifest = _read_manifest(manifest_path)
        with self.db.transaction(immediate=True) as conn:
            for spec in manifest.get("skills", []):
                if not spec.get("package_path"):
                    continue
                skill_code = spec["skill_code"]
                row = conn.execute(
                    "SELECT package_path FROM skills WHERE skill_code = ? AND source_package_id = ?",
                    (skill_code, code),
                ).fetchone()
                suffix = f"/builtin_packs/{code}/{spec['package_path']}"
                if not row or not row["package_path"].replace("\\", "/").endswith(suffix):
                    continue
                path = str(_resolve_package_path(directory, spec["package_path"]))
                conn.execute("UPDATE skills SET package_path = ? WHERE skill_code = ?", (path, skill_code))
                for version in conn.execute("SELECT * FROM skill_versions WHERE skill_code = ?", (skill_code,)):
                    snapshot = from_json(version["snapshot_json"], {})
                    if snapshot.get("source_package_id") == code and snapshot.get("package_path") == row["package_path"]:
                        snapshot["package_path"] = path
                        conn.execute("UPDATE skill_versions SET snapshot_json = ? WHERE id = ?",
                                     (to_json(snapshot), version["id"]))
            conn.execute("UPDATE marketplace_packages SET source_url = ? WHERE id = ?", (url, package["id"]))
        package["source_url"] = url

    def list_catalog(self) -> list[dict]:
        installed = {
            row["package_code"]: row
            for row in self.db.fetchall("SELECT * FROM marketplace_packages WHERE status = 'installed'")
        }
        catalog: list[dict] = []
        for package_dir in sorted(BUILTIN_PACKS_DIR.iterdir(), key=lambda path: path.name):
            if not package_dir.is_dir() or not (package_dir / "plugin.json").is_file():
                continue
            manifest = json.loads((package_dir / "plugin.json").read_text(encoding="utf-8"))
            package_code = manifest["package_code"]
            catalog.append(
                {
                    "package_code": package_code,
                    "name": manifest.get("name", package_code),
                    "pack_type": manifest.get("pack_type", ""),
                    "version": manifest.get("version", "1.0.0"),
                    "author": manifest.get("author", "DevStudio"),
                    "description": manifest.get("description", ""),
                    "manifest_sha256": canonical_manifest_sha256(manifest),
                    "installed": package_code in installed,
                    "source_type": "builtin",
                    "source_url": manifest.get("source_url", ""),
                }
            )
        return catalog

    def list_installed(self) -> list[dict]:
        rows = self.db.fetchall("SELECT * FROM marketplace_packages ORDER BY updated_at DESC, package_code")
        return [self._format_package(row) for row in rows]

    def preview_package(self, source_type: str, source: str) -> dict:
        loaded = self._load_source(source_type, source)
        manifest = loaded.manifest
        errors: list[str] = []
        warnings: list[str] = []
        if not isinstance(manifest, dict):
            raise ValueError("Package manifest must be a JSON object")

        package_code = manifest.get("package_code")
        if not isinstance(package_code, str) or not SKILL_CODE_RE.fullmatch(package_code):
            errors.append("package_code must match ^[a-z0-9][a-z0-9_-]{1,63}$")
        if not isinstance(manifest.get("name"), str) or not manifest.get("name", "").strip():
            errors.append("Package name is required")
        if manifest.get("pack_type") not in PACK_TYPES:
            errors.append(f"pack_type must be one of {', '.join(PACK_TYPES)}")
        if not isinstance(manifest.get("version"), str) or not manifest.get("version", "").strip():
            errors.append("Package version is required")

        permissions: set[str] = set()
        skill_summaries: list[dict] = []
        skills = manifest.get("skills") or []
        if not isinstance(skills, list):
            errors.append("skills must be a list")
            skills = []
        if manifest.get("pack_type") == "skill_pack" and not skills:
            errors.append("skill_pack must contain at least one skill")
        for index, skill in enumerate(skills):
            valid, skill_errors = validate_skill_contract(skill)
            errors.extend(f"skills[{index}]: {error}" for error in skill_errors)
            if isinstance(skill, dict):
                skill_permissions = skill.get("permissions") or []
                if isinstance(skill_permissions, list):
                    permissions.update(permission for permission in skill_permissions if isinstance(permission, str))
                skill_summaries.append(
                    {
                        "skill_code": skill.get("skill_code", ""),
                        "risk_level": compute_risk_level(skill_permissions),
                        "permissions": skill_permissions,
                    }
                )
        max_risk = compute_risk_level(sorted(permissions))
        manifest_sha256 = canonical_manifest_sha256(manifest)
        expected_signature = manifest.get("signature_sha256")
        if expected_signature:
            signature_verified = isinstance(expected_signature, str) and hmac.compare_digest(
                expected_signature.lower(), manifest_sha256
            )
            if not signature_verified:
                errors.append("Manifest signature_sha256 does not match its canonical SHA-256")
        else:
            signature_verified = False

        return {
            "valid": not errors,
            "errors": errors,
            "warnings": warnings,
            "manifest": manifest,
            "manifest_sha256": manifest_sha256,
            "signature_verified": signature_verified,
            "local_verified": True,
            "risk_summary": {
                "permissions": sorted(permissions),
                "max_risk": max_risk,
                "max_risk_level": max_risk,
                "skills": skill_summaries,
            },
            "source_type": source_type,
            "source_url": manifest.get("source_url") or loaded.source_url,
            "_package_dir": str(loaded.package_dir) if loaded.package_dir else "",
        }

    def install_package(
        self,
        source_type: str,
        source: str,
        auto_approve_console: bool = False,
    ) -> dict:
        preview = self.preview_package(source_type, source)
        if not preview["valid"]:
            raise ValueError("Package validation failed: " + "; ".join(preview["errors"]))
        manifest = preview["manifest"]
        package_code = manifest["package_code"]
        package_dir = Path(preview["_package_dir"]) if preview["_package_dir"] else None
        pack_type = manifest["pack_type"]
        resources: list[dict] = []

        if pack_type == "skill_pack":
            resources.extend(self._install_skills(manifest, package_dir, auto_approve_console))
        elif pack_type == "rag_pack":
            resources.extend(self._install_rag_pack(manifest, package_dir))
        elif pack_type == "mcp_pack":
            resources.extend(self._install_mcp_pack(manifest, builtin=source_type == "builtin"))
        elif pack_type == "prompt_pack":
            resources.extend(self._install_prompt_pack(manifest))
        elif pack_type == "workflow_pack":
            resources.extend(self._install_workflow_pack(manifest))
        elif pack_type == "benchmark_pack":
            resources.extend(self._install_benchmark_pack(manifest))

        previous = self.db.fetchone(
            "SELECT * FROM marketplace_packages WHERE package_code = ?",
            (package_code,),
        )
        install_count = int(previous["install_count"] if previous else 0) + 1
        package_id = previous["id"] if previous else new_id("mkt")
        now = utc_now_iso()
        source_url = manifest.get("source_url") or preview["source_url"]
        self.db.execute(
            """
            INSERT INTO marketplace_packages
                (id, package_code, name, pack_type, version, source_type, source_url,
                 author, manifest_sha256, signature_verified, local_verified, install_count,
                 status, manifest_json, installed_resources_json, installed_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'installed', ?, ?, ?, ?)
            ON CONFLICT(package_code) DO UPDATE SET
                name = excluded.name,
                pack_type = excluded.pack_type,
                version = excluded.version,
                source_type = excluded.source_type,
                source_url = excluded.source_url,
                author = excluded.author,
                manifest_sha256 = excluded.manifest_sha256,
                signature_verified = excluded.signature_verified,
                local_verified = excluded.local_verified,
                install_count = excluded.install_count,
                status = 'installed',
                manifest_json = excluded.manifest_json,
                installed_resources_json = excluded.installed_resources_json,
                installed_at = excluded.installed_at,
                updated_at = excluded.updated_at
            """,
            (
                package_id,
                package_code,
                manifest["name"],
                pack_type,
                manifest["version"],
                source_type,
                source_url,
                manifest.get("author") or "Unknown",
                preview["manifest_sha256"],
                1 if preview["signature_verified"] else 0,
                1 if preview["local_verified"] else 0,
                install_count,
                to_json(manifest),
                to_json(resources),
                now,
                now,
            ),
        )
        row = self.db.fetchone("SELECT * FROM marketplace_packages WHERE package_code = ?", (package_code,))
        if not row:
            raise RuntimeError(f"Package '{package_code}' could not be loaded after installation")
        return self._format_package(row)

    def uninstall_package(self, package_code: str) -> dict:
        row = self.db.fetchone("SELECT * FROM marketplace_packages WHERE package_code = ?", (package_code,))
        if not row:
            raise ValueError(f"Marketplace package '{package_code}' not found")
        now = utc_now_iso()
        self.db.execute(
            "UPDATE marketplace_packages SET status = 'uninstalled', updated_at = ? WHERE package_code = ?",
            (now, package_code),
        )
        skill_codes = [
            skill.get("skill_code")
            for skill in from_json(row["manifest_json"], {}).get("skills", [])
            if skill.get("skill_code")
        ]
        self.db.execute(
            """
            UPDATE skills SET enabled = 0, updated_at = ?
            WHERE source_package_id = ? OR source_package_id = ?
            """,
            (now, package_code, row["id"]),
        )
        return {"package_code": package_code, "status": "uninstalled", "disabled_skills": skill_codes}

    def _load_source(self, source_type: str, source: str) -> _LoadedPackage:
        if not isinstance(source, str) or not source.strip():
            raise ValueError("Package source must be non-empty")
        if source_type == "builtin":
            package_code = source.strip()
            if not SKILL_CODE_RE.fullmatch(package_code):
                raise ValueError("Invalid built-in package code")
            package_dir = BUILTIN_PACKS_DIR / package_code
            manifest_path = package_dir / "plugin.json"
            if not manifest_path.is_file():
                raise ValueError(f"Built-in package '{package_code}' not found")
            return _LoadedPackage(_read_manifest(manifest_path), package_dir, manifest_path.as_uri())
        if source_type == "local":
            return self._load_local(Path(source).expanduser())
        if source_type == "skill_md":
            path: Path | None = None
            if "\n" not in source and "\r" not in source:
                candidate = Path(source).expanduser()
                try:
                    if candidate.is_file():
                        path = candidate
                except OSError:
                    path = None
            if path is not None:
                content = path.read_text(encoding="utf-8")
                source_name = path.parent.name if path.stem.upper() == "SKILL" else path.stem
                source_url = path.resolve().as_uri()
                package_dir = path.resolve().parent
            else:
                content = source
                source_name = "external-skill"
                source_url = ""
                package_dir = None
            manifest = convert_skill_md_to_manifest(content, source_name=source_name, source_url=source_url)
            return _LoadedPackage(manifest, package_dir, source_url)
        if source_type == "url":
            if source.lower().startswith("file:"):
                parsed = urlparse(source)
                if parsed.netloc.lower() not in ("", "localhost") or parsed.query or parsed.fragment:
                    raise ValueError("Expected a local file URI")
                return self._load_local(Path(url2pathname(parsed.path)))
            content = self._fetch_url(source)
            return self._manifest_from_remote_content(source, content)
        if source_type == "github":
            return self._load_github(source)
        raise ValueError(f"Unsupported package source_type '{source_type}'")

    def _load_local(self, path: Path) -> _LoadedPackage:
        resolved = path.resolve()
        if resolved.is_dir():
            manifest_path = resolved / "plugin.json"
            skill_md_path = resolved / "SKILL.md"
            if manifest_path.is_file():
                return _LoadedPackage(_read_manifest(manifest_path), resolved, manifest_path.as_uri())
            if skill_md_path.is_file():
                manifest = convert_skill_md_to_manifest(
                    skill_md_path.read_text(encoding="utf-8"),
                    source_name=resolved.name,
                    source_url=skill_md_path.as_uri(),
                )
                return _LoadedPackage(manifest, resolved, skill_md_path.as_uri())
            raise ValueError(f"Local package directory '{resolved}' contains neither plugin.json nor SKILL.md")
        if not resolved.is_file():
            raise ValueError(f"Local package source does not exist: {resolved}")
        if resolved.name == "plugin.json":
            return _LoadedPackage(_read_manifest(resolved), resolved.parent, resolved.as_uri())
        if resolved.name == "SKILL.md":
            manifest = convert_skill_md_to_manifest(
                resolved.read_text(encoding="utf-8"),
                source_name=resolved.parent.name,
                source_url=resolved.as_uri(),
            )
            return _LoadedPackage(manifest, resolved.parent, resolved.as_uri())
        raise ValueError("Local package file must be named plugin.json or SKILL.md")

    def _manifest_from_remote_content(self, source_url: str, content: str) -> _LoadedPackage:
        path = urlparse(source_url).path
        if path.endswith("plugin.json") or content.lstrip().startswith("{"):
            try:
                manifest = json.loads(content)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Remote plugin.json is invalid: {exc}") from exc
        else:
            manifest = convert_skill_md_to_manifest(content, source_name="external-skill", source_url=source_url)
        if not isinstance(manifest, dict):
            raise ValueError("Remote package manifest must be a JSON object")
        return _LoadedPackage(manifest, None, source_url)

    def _load_github(self, source: str) -> _LoadedPackage:
        if source.startswith("github:"):
            repository = source[len("github:") :].strip("/")
        else:
            parsed = urlparse(source)
            if parsed.netloc.lower() not in ("github.com", "www.github.com"):
                raise ValueError("GitHub source must be github:owner/repo or a github.com repository URL")
            repository = parsed.path.strip("/")
        repository = re.sub(r"\.git$", "", repository)
        parts = repository.split("/")
        if len(parts) != 2 or not all(parts):
            raise ValueError("GitHub source must identify exactly owner/repo")
        owner, repo = parts
        errors: list[str] = []
        for branch in ("main", "master"):
            for filename in ("plugin.json", "SKILL.md"):
                url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{filename}"
                try:
                    content = self._fetch_url(url)
                    loaded = self._manifest_from_remote_content(url, content)
                    loaded.source_url = source
                    if filename == "SKILL.md":
                        loaded.manifest["source_url"] = source
                    return loaded
                except Exception as exc:
                    errors.append(f"{url}: {exc}")
        raise RuntimeError(
            f"Unable to load GitHub package '{owner}/{repo}'. Tried plugin.json and SKILL.md on main/master. "
            + " | ".join(errors)
        )

    @staticmethod
    def _fetch_url(url: str) -> str:
        try:
            with httpx.Client(timeout=10.0, follow_redirects=True) as client:
                response = client.get(url)
                response.raise_for_status()
                return response.text
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Unable to fetch package URL '{url}': {exc}") from exc

    def _install_skills(
        self,
        manifest: dict,
        package_dir: Path | None,
        auto_approve_console: bool,
    ) -> list[dict]:
        resources: list[dict] = []
        for raw_skill in manifest["skills"]:
            skill = dict(raw_skill)
            if skill["execution_type"] == "code":
                if package_dir is None:
                    raise ValueError(
                        f"Code skill '{skill['skill_code']}' requires a local package directory containing its entrypoint"
                    )
                skill["package_path"] = str(_resolve_package_path(package_dir, skill.get("package_path") or "."))
            elif skill.get("package_path") and package_dir is not None:
                skill["package_path"] = str(_resolve_package_path(package_dir, skill["package_path"]))
            else:
                skill["package_path"] = ""
            skill["source_package_id"] = manifest["package_code"]
            registered = self.skill_registry.register_skill(
                skill,
                changelog=f"Installed from marketplace package {manifest['package_code']} {manifest['version']}",
            )
            if auto_approve_console:
                self.skill_registry.approvals.set_approval(
                    skill["skill_code"],
                    "skill_console",
                    "approved",
                    approved_by="marketplace_install",
                    reason="Auto-approved for the Skills console only",
                    permissions_snapshot=skill["permissions"],
                )
            resources.append(
                {
                    "type": "skill",
                    "skill_code": registered["skill_code"],
                    "version": registered["version"],
                }
            )
        return resources

    def _install_rag_pack(self, manifest: dict, package_dir: Path | None) -> list[dict]:
        if package_dir is None and any("path" in document for document in manifest.get("documents", [])):
            raise ValueError("RAG documents referenced by path require a local package directory")
        rag = self._get_rag_service()
        resources: list[dict] = []
        for document in manifest.get("documents", []):
            if "content" in document:
                content = document["content"]
            else:
                document_path = _resolve_package_path(package_dir, document["path"])
                content = document_path.read_text(encoding="utf-8")
            result = rag.ingest_document(
                collection=document.get("collection") or manifest.get("collection") or "default",
                source_path=document.get("source_path") or document.get("path") or "document.md",
                content=content,
                doc_type=document.get("doc_type"),
                allowed_principals=document.get("allowed_principals"),
                metadata=document.get("metadata"),
            )
            resources.append({"type": "rag_document", **result})
        return resources

    def _install_mcp_pack(self, manifest: dict, *, builtin: bool) -> list[dict]:
        mcp = self._get_mcp_service()
        servers = manifest.get("servers") or ([manifest["server"]] if manifest.get("server") else [])
        resources: list[dict] = []
        settings = get_settings()
        root = settings.resource_root if builtin else settings.project_root
        for server in servers:
            command = server.get("command", "")
            if builtin and command == "python3":
                command = sys.executable
            args = [
                str(root / argument)
                if isinstance(argument, str) and argument.startswith("scripts/")
                else argument
                for argument in server.get("args", [])
            ]
            result = mcp.register_server(
                name=server["name"],
                transport=server.get("transport", "stdio"),
                command=command,
                args=args,
                url=server.get("url", ""),
                env=server.get("env"),
                description=server.get("description", ""),
                enabled=server.get("enabled", True),
            )
            resources.append({"type": "mcp_server", "id": result.get("id"), "name": result.get("name")})
        return resources

    def _install_prompt_pack(self, manifest: dict) -> list[dict]:
        prompts = manifest.get("prompts") or ([manifest["prompt"]] if manifest.get("prompt") else [])
        resources: list[dict] = []
        for prompt in prompts:
            result = self.llm_provider.create_prompt_version(
                prompt_code=prompt["prompt_code"],
                agent_code=prompt["agent_code"],
                system_prompt=prompt["system_prompt"],
                user_template=prompt.get("user_template", "{{input}}"),
                notes=prompt.get("notes", ""),
                activate=prompt.get("activate", True),
            )
            resources.append(
                {
                    "type": "prompt",
                    "prompt_code": result["prompt_code"],
                    "version": result["version"],
                }
            )
        return resources

    def _install_workflow_pack(self, manifest: dict) -> list[dict]:
        workflow_service = self._get_workflow_service()
        workflows = manifest.get("workflows") or ([manifest["workflow"]] if manifest.get("workflow") else [])
        resources: list[dict] = []
        for workflow in workflows:
            result = workflow_service.create_workflow(
                name=workflow["name"],
                description=workflow.get("description", ""),
                definition=workflow["definition"],
            )
            if not result.get("validation", {}).get("valid", False):
                raise ValueError(f"Workflow '{workflow['name']}' is invalid: {result.get('validation')}")
            resources.append({"type": "workflow", "id": result["id"], "name": result["name"]})
        return resources

    def _install_benchmark_pack(self, manifest: dict) -> list[dict]:
        rag = self._get_rag_service()
        resources: list[dict] = []
        for gold_set in manifest.get("gold_sets", []):
            collection = gold_set.get("collection", "default")
            expected = {
                "name": gold_set["name"],
                "query": gold_set.get("query", ""),
                "expected_chunk_ids": gold_set.get("expected_chunk_ids") or [],
                "expected_sources": gold_set.get("expected_sources") or [],
                "expected_keywords": gold_set.get("expected_keywords") or [],
                "notes": gold_set.get("notes", ""),
            }
            result = next(
                (
                    existing
                    for existing in rag.list_gold_sets(collection)
                    if all(existing.get(key) == value for key, value in expected.items())
                ),
                None,
            )
            if result is None:
                result = rag.create_gold_set(
                    name=gold_set["name"],
                    collection=collection,
                    query=gold_set.get("query", ""),
                    expected_chunk_ids=gold_set.get("expected_chunk_ids"),
                    expected_sources=gold_set.get("expected_sources"),
                    expected_keywords=gold_set.get("expected_keywords"),
                    notes=gold_set.get("notes", ""),
                )
            resources.append({"type": "rag_gold_set", "id": result["id"], "name": result["name"]})
        return resources

    def _get_rag_service(self) -> Any:
        if self.rag_service is None:
            self.rag_service = RagService(db=self.db, llm_provider=self.llm_provider)
            self.skill_registry.rag_service = self.rag_service
        return self.rag_service

    def _get_mcp_service(self) -> Any:
        if self.mcp_service is None:
            self.mcp_service = McpService(db=self.db)
            self.skill_registry.mcp_service = self.mcp_service
        return self.mcp_service

    def _get_workflow_service(self) -> Any:
        if self.workflow_service is None:
            self.workflow_service = WorkflowCompilerService(
                db=self.db,
                llm_provider=self.llm_provider,
                rag_service=self._get_rag_service(),
                skill_registry=self.skill_registry,
                mcp_service=self._get_mcp_service(),
            )
        return self.workflow_service

    @staticmethod
    def _format_package(row: dict) -> dict:
        return {
            **row,
            "signature_verified": bool(row["signature_verified"]),
            "local_verified": bool(row["local_verified"]),
            "manifest": from_json(row["manifest_json"], {}),
            "installed_resources": from_json(row["installed_resources_json"], []),
        }


def _read_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid package manifest '{path}': {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError(f"Package manifest '{path}' must contain a JSON object")
    return manifest


def _resolve_package_path(package_dir: Path | None, relative_path: str) -> Path:
    if package_dir is None:
        raise ValueError("A local package directory is required")
    root = package_dir.resolve()
    resolved = (root / relative_path).resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"Package resource path escapes its package directory: {relative_path}")
    return resolved
