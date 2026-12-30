"""Docs and configuration use generic examples, not one machine's or person's own.

Scans every tracked text file for home-folder paths and personal mailbox
addresses. Use ``$PP/...`` or ``~/...`` for paths and ``you@example.com``.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_PATTERNS = {
    "home-folder path": re.compile(
        r"/(?:Users|home)/(?!(?:you|user|name|me)/)[A-Za-z][\w.-]*/|/root/"
    ),
    "personal email address": re.compile(
        r"[\w.+-]+@(?:gmail|googlemail|outlook|hotmail|yahoo|icloud|proton|protonmail)\.\w+"
    ),
}


def _tracked_files() -> list:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [ROOT / name for name in out.decode().split("\0") if name]


@pytest.mark.parametrize("kind", _PATTERNS)
def test_no_personal_values_in_tracked_files(kind):
    hits = []
    for path in _tracked_files():
        if not path.is_file() or path == Path(__file__).resolve():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        hits += [
            f"{path.relative_to(ROOT)}:{number}"
            for number, line in enumerate(lines, 1)
            if _PATTERNS[kind].search(line)
        ]
    assert not hits, f"{kind} in: {', '.join(hits)}"
