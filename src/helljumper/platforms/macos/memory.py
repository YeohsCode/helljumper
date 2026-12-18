"""Monitor physical headroom and macOS memory pressure separately."""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache

GIB = 1 << 30
LOAD_BUDGET = 4 * GIB
SAFETY_MARGIN = GIB


@lru_cache(maxsize=1)
def physical_bytes():
    return int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"]))


@dataclass(frozen=True)
class Memory:
    unused: int
    file_backed: int
    inactive_file_floor: int
    pressure: int

    @property
    def headroom(self):
        # Credit only the conservative lower bound on inactive file cache.
        return self.unused + self.inactive_file_floor - SAFETY_MARGIN

    def allows(self, reserve=0, *, total_bytes=None):
        if total_bytes is None:
            total_bytes = physical_bytes()
        return (
            self.pressure == 1 and self.headroom >= (total_bytes + 19) // 20 + reserve
        )


def snapshot():
    if sys.platform != "darwin":
        raise RuntimeError("Local MLX inference requires macOS")
    stats = subprocess.check_output(["/usr/bin/vm_stat"], text=True)
    page = re.search(r"page size of (\d+) bytes", stats)
    counts = dict(re.findall(r"^([\w -]+):\s+(\d+)", stats, re.MULTILINE))
    if page is None:
        raise RuntimeError("Cannot measure unified memory. Model loading blocked.")

    def size(name):
        if name not in counts:
            raise RuntimeError(f"Missing vm_stat counter: {name}")
        return int(page[1]) * int(counts[name])

    speculative = size("Pages speculative")
    backed = size("File-backed pages")
    # Lower bound only. Exclude speculative pages to avoid double counting.
    inactive_files = max(
        0, min(backed - speculative, size("Pages inactive") - size("Anonymous pages"))
    )
    pressure = int(
        subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"]
        )
    )
    return Memory(size("Pages free") + speculative, backed, inactive_files, pressure)


def unused_bytes():
    return snapshot().unused


def require_headroom(reserve=LOAD_BUDGET):
    memory = snapshot()
    if os.getenv("HELLJUMPER_MEMORY_POLICY") == "pressure":
        if memory.pressure != 1:
            raise RuntimeError("macOS memory pressure elevated. Inference stopped.")
        return
    if not memory.allows(reserve):
        raise RuntimeError(
            f"Memory guard: {memory.unused / GIB:.2f} GiB unused, "
            f"pressure level {memory.pressure}, reserve {reserve / GIB:.2f} GiB. "
            "Inference blocked to stay below the 95% ceiling."
        )
