"""Inspect the pinned OSWorld 2.1 streaming tasks for a native macOS port."""

import argparse
import ast
import hashlib
import json
import platform
from pathlib import Path

if __package__:
    from .prepare import DEFAULT, PIN, RELEASE, assets_dir, digest, inputs
else:
    from prepare import DEFAULT, PIN, RELEASE, assets_dir, digest, inputs


def offline_ids(root):
    data = (root / "evaluation_examples/test_v2_offline_no_internet.json").read_bytes()
    if (
        hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        != PIN["groups"]["test_v2_offline_no_internet"]
    ):
        raise ValueError("Offline task list has changed")
    return set(json.loads(data)["tasks"])


def inspect_task(path, expected):
    if not path.is_file():
        return {"status": "missing_task"}
    if digest(path) != expected:
        return {"status": "hash_mismatch"}
    # Do not import task modules or pass task code, answers or graders to the agent.
    tree = ast.parse(path.read_bytes())
    methods = set()
    calls = set()
    flags = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {
            "setup",
            "evaluate",
            "get_phases",
        }:
            methods.add(node.name)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr
            in {
                "launch",
                "execute",
                "download",
                "get_file",
                "get_screenshot",
                "execute_python_command",
                "get_vm_file",
                "get_vm_platform",
                "get_vm_window_size",
            }
        ):
            calls.add(node.func.attr)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for name, patterns in {
                "linux_paths": ("/home/", "/usr/bin/", "/opt/", "/etc/"),
                "linux_desktop": (
                    "xdotool",
                    "wmctrl",
                    "gsettings",
                    "xclip",
                    "systemctl",
                    "xrandr",
                    "dbus-",
                ),
                "browser": (
                    "chromium",
                    "google-chrome",
                    "playwright",
                    "localhost:9222",
                ),
                "shell": ("bash", "/bin/sh", "sudo "),
                "web": ("https://", "http://", "website_host_suffix"),
            }.items():
                if any(p in node.value.lower() for p in patterns):
                    flags.add(name)
    return {
        "status": "needs_native_review",
        "methods": sorted(methods),
        "controller_calls": sorted(calls),
        "indicators": sorted(flags),
    }


def access(repo):
    from huggingface_hub import HfApi
    from huggingface_hub.errors import HfHubHTTPError

    try:
        HfApi().auth_check(repo_id=repo, repo_type="dataset")
    except HfHubHTTPError as exc:
        return f"HTTP {exc.response.status_code}"
    return "granted"


def fetch_task(repo, key, expected, path):
    from huggingface_hub import hf_hub_download

    source = Path(
        hf_hub_download(
            repo, f"task_{key}.py", repo_type="dataset", revision=PIN["tasks"]
        )
    )
    content = source.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"Official task {key} failed verification")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as dest:
        dest.write(content)


def inspect(root, check_access=False, fetch_tasks=False):
    release, tasks = inputs(root, "streaming")
    offline = offline_ids(root)
    if sorted(set(tasks) & offline) != sorted(PIN["streaming_offline"]):
        raise ValueError("Different offline group")
    repos = {}
    for key in ("tasks", "assets"):
        spec = release[key]
        if spec["commit"] != PIN[key]:
            raise ValueError("Release revision mismatch")
        repo = spec["repository"]
        repos[key] = {
            "repo": repo,
            "access": access(repo) if check_access or fetch_tasks else "not_checked",
        }
    rows = []
    for key, expected in tasks.items():
        path = root / "evaluation_examples/task_class" / f"task_{key}.py"
        if fetch_tasks and not path.exists() and repos["tasks"]["access"] == "granted":
            fetch_task(repos["tasks"]["repo"], key, expected, path)
        rows.append(
            {"id": key, "offline_group": key in offline, **inspect_task(path, expected)}
        )
    return {
        "release": RELEASE,
        "host": platform.system(),
        "architecture": platform.machine(),
        "official_image_platforms": {
            key: sorted(value) for key, value in release["provider_images"].items()
        },
        "repositories": repos,
        "asset_inventory_present": (assets_dir(root) / ".verified.json").is_file(),
        "tasks": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--check-access", action="store_true")
    parser.add_argument(
        "--fetch-tasks",
        action="store_true",
        help="Fetch missing task definitions only, without executing them",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            inspect(args.root.resolve(), args.check_access, args.fetch_tasks), indent=2
        )
    )
