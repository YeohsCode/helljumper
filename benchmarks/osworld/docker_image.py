"""Download the release-pinned Docker guest image in resumable HTTP ranges."""

import argparse
import concurrent.futures
import fcntl
import http.client
import json
import re
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

if __package__:
    from .prepare import DEFAULT, digest, inputs
else:
    from prepare import DEFAULT, digest, inputs

BLOCK = 32 * 1024**2


def specification(root):
    release, _ = inputs(root, "streaming")
    return release["provider_images"]["docker"]["ubuntu"]


def paths(root, spec):
    archive = root / "docker_vm_data" / spec["artifact_path"]
    return (
        archive,
        archive.with_suffix(""),
        archive.parent / ("parts-" + spec["artifact_sha256"][7:23]),
    )


def transfer(url, path, start, length):
    failures = 0
    while True:
        offset = path.stat().st_size if path.exists() else 0
        if offset == length:
            return path
        if offset > length:
            raise ValueError(f"Invalid block length {path.name}")
        first, last = start + offset, start + length - 1
        req = urllib.request.Request(
            url,
            headers={"Range": f"bytes={first}-{last}", "Accept-Encoding": "identity"},
        )
        try:
            with urllib.request.urlopen(req, timeout=24) as res:
                match = re.fullmatch(
                    r"bytes (\d+)-(\d+)/(\d+)", res.headers.get("Content-Range", "")
                )
                if (
                    res.status != 206
                    or not match
                    or (int(match[1]), int(match[2])) != (first, last)
                ):
                    raise ValueError(f"Invalid Content-Range for {path.name}")
                with path.open("ab", buffering=0) as out:
                    remaining = length - offset
                    while remaining:
                        data = res.read(min(128 * 1024, remaining))
                        if not data:
                            break
                        out.write(data)
                        remaining -= len(data)
        except (OSError, http.client.HTTPException) as exc:
            print(
                "retry",
                path.name,
                offset,
                type(exc).__name__,
                getattr(exc, "code", None),
                flush=True,
            )
        current = path.stat().st_size if path.exists() else 0
        if current <= offset:
            failures += 1
            if failures >= 8:
                raise RuntimeError(f"No progress on {path.name}")
            time.sleep(min(2**failures, 15))
        else:
            failures = 0


def obtain(root, workers):
    spec = specification(root)
    archive, disk, parts = paths(root, spec)
    size = spec["artifact_size"]
    expected = spec["artifact_sha256"].removeprefix("sha256:")
    parts.mkdir(parents=True, exist_ok=True)
    with (parts / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if disk.exists():
            if disk.with_suffix(".sha256").read_text().strip() != digest(disk):
                raise ValueError("Existing disk failed verification")
            return
        if not archive.exists():
            url = f"https://huggingface.co/datasets/{spec['artifact_repository']}/resolve/{spec['artifact_revision']}/{archive.name}"
            offsets = range(0, size, BLOCK)

            def fetch(start):
                return transfer(
                    url,
                    parts / f"{start // BLOCK:04d}.part",
                    start,
                    min(BLOCK, size - start),
                )

            with concurrent.futures.ThreadPoolExecutor(workers) as pool:
                files = list(pool.map(fetch, offsets))
            print("verifying archive", flush=True)
            tmp = archive.with_suffix(".assembling")
            if shutil.disk_usage(parts).free < size + 2 * 1024**3:
                raise OSError("Insufficient free space for assembly")
            with tmp.open("wb") as out:
                for path in files:
                    with path.open("rb") as src:
                        shutil.copyfileobj(src, out, 2**20)
            if tmp.stat().st_size != size or digest(tmp) != expected:
                raise ValueError("Image SHA-256 mismatch")
            tmp.replace(archive)
        elif digest(archive) != expected:
            raise ValueError("Existing archive failed verification")
        for path in parts.glob("*.part"):
            path.unlink()
        print("extracting verified archive", flush=True)
        with zipfile.ZipFile(archive) as z:
            item = z.getinfo(disk.name)
            if shutil.disk_usage(parts).free < item.file_size + 2 * 1024**3:
                raise OSError("Insufficient free space for extraction")
            tmp = disk.with_suffix(".partial")
            with z.open(item) as src, tmp.open("wb") as out:
                shutil.copyfileobj(src, out, 2**20)
        checksum = digest(tmp)
        disk.with_suffix(".sha256").write_text(checksum + "\n")
        tmp.replace(disk)
        print(json.dumps({"verified_disk": disk.name, "sha256": checksum}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.workers <= 24:
        parser.error("workers must be between 1 and 24")
    obtain(args.root.resolve(), args.workers)
