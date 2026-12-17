"""Download and verify the pinned OSWorld release files."""

import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT = HERE.parents[1] / ".local/osworld/upstream"
PIN = json.loads((HERE / "source.json").read_text())
RELEASE = PIN["release"]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inputs(root, suite):
    ledger = root / "benchmark_releases" / f"{RELEASE}.json"
    if digest(ledger) != PIN["ledger_sha256"]:
        raise ValueError("Wrong upstream release ledger")
    release = json.loads(ledger.read_text())
    spec = release["task_hash_manifest"]
    manifest = root / spec["path"]
    if "sha256:" + digest(manifest) != spec["sha256"]:
        raise ValueError("Wrong task hash manifest")
    hashes = json.loads(manifest.read_text())["files"]
    group = "streaming_interaction" if suite == "streaming" else "test_v2"
    raw = (root / "evaluation_examples" / f"{group}.json").read_bytes()
    if hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest() != PIN["groups"][group]:
        raise ValueError("Upstream task group changed")
    ids = json.loads(raw)["streaming_interaction" if suite == "streaming" else "tasks"]
    if ids != json.loads((HERE / f"{suite}.json").read_text())["tasks"]:
        raise ValueError("Local suite differs from upstream")
    return release, {key: hashes[f"task_{key}.py"]["sha256"] for key in ids}


def verify_tasks(root, tasks):
    for key, expected in tasks.items():
        path = root / f"evaluation_examples/task_class/task_{key}.py"
        if digest(path) != expected:
            raise ValueError(f"Unexpected task file {path}")


def assets_dir(root):
    return root / "cache" / f"assets-{PIN['assets']}"


def verify_streaming_assets(root, tasks):
    folder = assets_dir(root)
    ledger = json.loads((HERE / "streaming-assets.json").read_text())
    for key in tasks:
        required = {k: v for k, v in ledger.items() if k.startswith(f"task_{key}/")}
        if not required and key != "052":
            raise ValueError(f"Missing asset manifest for task {key}")
        for name, expected in required.items():
            path = folder / name
            if len(expected) == 64:
                actual = digest(path)
            else:
                data = path.read_bytes()
                actual = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            if actual != expected:
                raise ValueError(f"Invalid asset {name}")


def prepare_image(root, spec):
    from huggingface_hub import hf_hub_download

    folder = root / "docker_vm_data"
    archive = Path(
        hf_hub_download(
            spec["artifact_repository"],
            spec["artifact_path"],
            repo_type="dataset",
            revision=spec["artifact_revision"],
            local_dir=folder,
        )
    )
    if (
        archive.stat().st_size != spec["artifact_size"]
        or "sha256:" + digest(archive) != spec["artifact_sha256"]
    ):
        raise ValueError("Invalid OSWorld VM archive")
    disk = archive.with_suffix("")
    checksum = disk.with_suffix(".sha256")
    if disk.exists():
        if checksum.is_file() and checksum.read_text().strip() == digest(disk):
            return
        raise ValueError(f"Refusing to overwrite unverified image {disk}")
    temp = disk.with_suffix(".partial")
    with (
        zipfile.ZipFile(archive) as contents,
        contents.open(disk.name) as src,
        temp.open("wb") as dst,
    ):
        shutil.copyfileobj(src, dst, length=2**20)
    checksum.write_text(digest(temp) + "\n")
    temp.replace(disk)


def selected_assets(entries, requested):
    available = {item.rfilename: item for item in entries}
    if not isinstance(requested, list) or not requested:
        raise ValueError("Expected a nonempty JSON list of task asset paths")
    for name in requested:
        if (
            not isinstance(name, str)
            or Path(name).is_absolute()
            or ".." in Path(name).parts
            or name not in available
        ):
            raise ValueError(f"Invalid or unknown asset {name!r}")
    return [available[name] for name in sorted(set(requested))]


def prepare(root, suite, image, asset_list=None):
    from huggingface_hub import HfApi, hf_hub_download, snapshot_download
    from huggingface_hub.errors import HfHubHTTPError

    release, tasks = inputs(root, suite)
    print(RELEASE, *tasks, flush=True)
    sources = {}
    blocked = []
    for name in ("tasks", "assets") if asset_list else ("tasks",):
        repo = release[name]
        if repo["commit"] != PIN[name]:
            raise ValueError(f"Wrong {name} revision")
        sources[name] = {
            "repo_id": repo["repository"],
            "repo_type": "dataset",
            "revision": PIN[name],
        }
        try:
            HfApi().auth_check(repo_id=repo["repository"], repo_type="dataset")
        except HfHubHTTPError as exc:
            blocked.append(
                f"{name} HTTP {exc.response.status_code} https://huggingface.co/datasets/{repo['repository']}"
            )
    if blocked:
        raise SystemExit("\n".join(blocked))
    snapshot_download(
        **sources["tasks"],
        local_dir=root / "evaluation_examples/task_class",
        allow_patterns=[f"task_{k}.py" for k in tasks],
    )
    verify_tasks(root, tasks)
    print(f"Verified {len(tasks)} task definitions")
    if image:
        prepare_image(root, release["provider_images"]["docker"]["ubuntu"])
    if asset_list is None:
        return
    folder = assets_dir(root)
    info = HfApi().dataset_info(
        release["assets"]["repository"], revision=PIN["assets"], files_metadata=True
    )
    entries = selected_assets(info.siblings, json.loads(asset_list.read_text()))
    sizes = {}
    for entry in entries:
        path = Path(
            hf_hub_download(
                **sources["assets"], filename=entry.rfilename, local_dir=folder
            )
        )
        size = path.stat().st_size
        if entry.lfs:
            valid = digest(path) == entry.lfs.sha256
        else:
            valid = (
                hashlib.sha1(b"blob %d\0" % size + path.read_bytes()).hexdigest()
                == entry.blob_id
            )
        if not valid or size != entry.size:
            raise ValueError(f"Invalid asset {path}")
        sizes[entry.rfilename] = size
    (folder / ".verified.json").write_text(json.dumps(sizes))
    print(f"Verified {len(sizes)} selected assets")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--suite", choices=("streaming", "all"), default="streaming")
    parser.add_argument(
        "--image", action="store_true", help="Also prepare the Docker guest disk"
    )
    parser.add_argument(
        "--asset-list",
        type=Path,
        help="JSON array of exact asset paths required by the reviewed tasks. Omit to fetch task definitions only.",
    )
    args = parser.parse_args()
    prepare(args.root.resolve(), args.suite, args.image, args.asset_list)
