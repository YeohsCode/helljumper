"""Bind executions to code, dependency versions and an identified checkpoint."""

import hashlib
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def execution_manifest(root, checkpoint=None):
    root = Path(root).resolve()
    sources = [*root.glob("src/**/*.py"), *root.glob("benchmarks/osworld/*.py")]
    sources += [root / "pyproject.toml", root / "uv.lock"]
    packages = {}
    for name in ("av", "pillow", "mlx", "mlx-vlm", "numpy"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {
        "git_commit": subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
        ).strip(),
        "git_worktree_dirty": bool(
            subprocess.check_output(
                ["git", "-C", str(root), "status", "--porcelain"], text=True
            ).strip()
        ),
        "source_sha256": {
            str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(sources)
            if p.is_file()
        },
        "packages": packages,
        "checkpoint": checkpoint,
    }
