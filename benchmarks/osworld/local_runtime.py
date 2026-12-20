"""Prepare the imports needed by the six pinned OSWorld streaming tasks."""

import shutil
from pathlib import Path


def prepare_runtime(root: Path, dest: Path):
    """Keep upstream setup, action and grading code. Defer unused connectors."""
    target = dest / "desktop_env"
    if target.exists():
        raise FileExistsError(target)
    shutil.copytree(
        root / "desktop_env",
        target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    # The upstream package imports every evaluator, including those for unrelated
    # applications. Only expose the functions referenced by the streaming suite.
    (target / "evaluators/metrics/__init__.py").write_text("")
    (target / "evaluators/getters/__init__.py").write_text(
        "from .general import get_vm_command_line\n"
        "from .state import get_state_with_cookie, get_state_file_with_cookie\n"
        "from .file import get_vm_file\n"
    )
    setup = target / "controllers/setup.py"
    text = setup.read_text()
    for name, imports in [
        (
            "_googledrive_setup",
            (
                "from pydrive.auth import GoogleAuth",
                "from pydrive.drive import GoogleDrive, GoogleDriveFile, GoogleDriveFileList",
            ),
        ),
        (
            "_chrome_close_tabs_setup",
            ("from desktop_env.evaluators.metrics.utils import compare_urls",),
        ),
    ]:
        for line in imports:
            if text.count(line + "\n") != 1:
                raise ValueError("Unexpected upstream imports")
            text = text.replace(line + "\n", "")
        at = text.index("\n", text.index("    def " + name + "(")) + 1
        text = (
            text[:at]
            + "".join("        " + line + "\n" for line in imports)
            + text[at:]
        )
    text = text.replace(
        "        while retry < MAX_RETRIES:\n",
        "        while retry < MAX_RETRIES:\n"
        '            health = getattr(self, "assert_guest_alive", None)\n'
        "            if health:\n"
        "                health()\n",
        1,
    )
    setup.write_text(extend_chrome_startup(text))
    env = target / "desktop_env.py"
    text = env.read_text()
    if text.count("MAX_RETRIES = 5 #") != 1:
        raise ValueError("Unexpected environment setup retry policy")
    # Preserve each failed setup as an explicit environment attempt.
    env.write_text(text.replace("MAX_RETRIES = 5 #", "MAX_RETRIES = 1 #"))


def extend_chrome_startup(text):
    """Only increase the pre-episode Chrome setup timeouts under emulation."""
    begin = text.index("    def _chrome_open_tabs_setup(")
    end = text.index("\n    def ", begin + 1)
    part = text[begin:end]
    part = part.replace(
        "            browser = None\n",
        "            health = getattr(self, 'assert_guest_alive', None)\n"
        "            if health:\n"
        "                health()\n"
        "            browser = None\n",
        1,
    )
    for old, new in [
        ("range(15)", "range(45)"),
        ("attempt < 14", "attempt < 44"),
        (
            "connect_over_cdp(remote_debugging_url)",
            "connect_over_cdp(remote_debugging_url, timeout=600000)",
        ),
        ("page.goto(url, timeout=60000)", "page.goto(url, timeout=240000)"),
    ]:
        if part.count(old) != 1:
            raise ValueError("Unexpected upstream Chrome setup")
        part = part.replace(old, new)
    return text[:begin] + part + text[end:]


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[2] / ".local/osworld"
    prepare_runtime(folder / "upstream", folder / "runtime")
