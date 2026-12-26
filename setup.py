"""Build the web application once, including when publishing a source archive."""

import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

ROOT = Path(__file__).resolve().parent
BUNDLE = Path("app/_bundled")


def stage_resources(destination: Path) -> None:
    target = destination / BUNDLE
    if target.resolve() == ROOT / BUNDLE:
        raise ValueError("Use a build directory separate from the source tree")
    if target.exists():
        # A previous wheel build may have left assets with obsolete hashes.
        shutil.rmtree(target)
    if (ROOT / BUNDLE / "web/dist/index.html").is_file():
        # The published sdist already contains the web build. Its users only need Python.
        shutil.copytree(ROOT / BUNDLE, target)
        return

    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Building DevStudio from a checkout requires Node.js and npm.")
    with TemporaryDirectory() as directory:
        # Avoid local .env files, stale dist assets and developer node_modules.
        web = Path(directory)
        for name in (
            "package.json", "package-lock.json", "index.html", "tsconfig.json",
            "vite.config.ts", "postcss.config.js", "tailwind.config.js",
        ):
            shutil.copyfile(ROOT / "web" / name, web / name)
        for name in ("src", "public"):
            shutil.copytree(ROOT / "web" / name, web / name)
        subprocess.run([npm, "ci", "--include=dev", "--prefer-offline", "--no-audit", "--no-fund"], cwd=web, check=True)
        subprocess.run([npm, "run", "build"], cwd=web, check=True)
        shutil.copytree(web / "dist", target / "web/dist")

    for path in ("scripts/mcp_demo_server.py", "tests/data/rag_chunking_gold.json"):
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, target / path)


class BuildPy(build_py):
    def run(self):
        super().run()
        if not self.editable_mode:
            stage_resources(Path(self.build_lib))


class Sdist(sdist):
    def make_release_tree(self, base_dir, files):
        super().make_release_tree(base_dir, files)
        stage_resources(Path(base_dir))


setup(cmdclass={"build_py": BuildPy, "sdist": Sdist})
