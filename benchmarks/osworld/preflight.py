"""Inspect the actual pinned environment before spending inference calls or disk space."""

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from helljumper.models.weights import MANIFEST, verify
from helljumper.platforms.macos.memory import require_headroom, snapshot
from helljumper.provenance import execution_manifest

from .prepare import DEFAULT, PIN, digest, inputs, verify_streaming_assets, verify_tasks


def inspect(root, task, backend="efficientstream-mlx", runtime_path=None):
    report = {
        "scope": "actual environment preflight; no inference or task evaluation",
        "release": PIN,
        "task": task,
        "score": None,
        "accepted": False,
        "provenance": execution_manifest(
            Path(__file__).resolve().parents[2], MANIFEST[backend]
        ),
        "checks": {},
        "blockers": [],
    }

    def check(name, action):
        try:
            report["checks"][name] = {"status": "verified", "detail": action()}
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            report["checks"][name] = {"status": "unavailable", "error": str(error)}
            report["blockers"].append(name)

    try:
        release, tasks = inputs(root, "streaming")
    except (OSError, ValueError) as error:
        report["checks"]["release"] = {"status": "unavailable", "error": str(error)}
        report["blockers"].append("release")
        report["status"] = "unavailable"
        return report
    if task not in tasks:
        raise ValueError("Task is outside the pinned OSWorld streaming group")
    selected = {task: tasks[task]}
    check("task", lambda: (verify_tasks(root, selected), selected)[1])
    check(
        "assets",
        lambda: (verify_streaming_assets(root, selected), "verified for selected task")[
            1
        ],
    )

    def evaluator():
        revision = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
        ).strip()
        if revision != PIN["tree"]:
            raise ValueError("Upstream evaluator checkout differs from release pin")
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "diff",
                "--exit-code",
                PIN["tree"],
                "--",
                "desktop_env",
                "task_loader.py",
            ],
            check=True,
            capture_output=True,
        )
        return {
            "revision": revision,
            "files": {
                str(p.relative_to(root)): digest(p)
                for p in sorted((root / "desktop_env/evaluators").rglob("*.py"))
            },
        }

    check("evaluator_source", evaluator)

    def runtime():
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); import desktop_env.desktop_env; import task_loader; from desktop_env.providers.docker.manager import DockerVMManager; from desktop_env.providers.docker.provider import DockerProvider",
                str(runtime_path or root),
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stderr[-2000:])
        return {
            "python": sys.executable,
            "runtime": str(runtime_path or root),
            "imports": "actual OSWorld runtime modules imported",
        }

    check("runtime_imports", runtime)
    check("checkpoint", lambda: str(verify(backend)))
    check("memory_measurement", lambda: asdict(snapshot()))
    check(
        "model_load_budget",
        lambda: (require_headroom(), "actual memory guard passed")[1],
    )
    spec = release["provider_images"]["docker"]["ubuntu"]
    disk = root / "docker_vm_data" / spec["artifact_path"].removesuffix(".zip")

    def image():
        if not disk.is_file():
            raise FileNotFoundError(f"Missing official guest disk: {disk}")
        checksum = disk.with_suffix(".sha256")
        if not checksum.is_file() or checksum.read_text().strip() != digest(disk):
            raise ValueError("Guest disk checksum does not match")
        return {"path": str(disk), "sha256": digest(disk)}

    check("guest_disk", image)
    report["disk_space"] = {
        "free_bytes": shutil.disk_usage(root).free,
        "official_archive_bytes": spec["artifact_size"],
        "archive_downloaded": disk.with_suffix(disk.suffix + ".zip").is_file(),
        "note": "Extraction, runtime container and guest write layer require additional space; archive size alone is insufficient.",
    }

    def docker():
        result = subprocess.run(
            ["docker", "info", "--format", "{{.OSType}} {{.Architecture}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return result.stdout.strip()

    check("docker_daemon", docker)
    report["status"] = (
        "ready_for_boot_validation" if not report["blockers"] else "unavailable"
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--task", default="052")
    parser.add_argument(
        "--runtime", type=Path, help="Actual import overlay passed to the OSWorld host"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = inspect(
        args.root.resolve(),
        args.task,
        runtime_path=args.runtime.resolve() if args.runtime else None,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {
                "status": report["status"],
                "blockers": report["blockers"],
                "out": str(args.out),
            }
        )
    )
    raise SystemExit(2 if report["blockers"] else 0)
