"""The module runs on anyone's server: no names, addresses, paths or people of the
server it was first built on (they live in guests/.env now). Real addresses, people's names
and Telegram ids are compared with a list kept OUTSIDE the repository, on that server only
(AGENTKENNEL_PRIVATE_VALUES): this file is public, and even a hash of such a value gives it
away. Where the list is absent that part is skipped, and says so."""

import json
import os
import re
import subprocess
import warnings
from pathlib import Path

import pytest

GUESTS = Path(__file__).resolve().parents[1]
FORBIDDEN = ("/home/ubuntu",)
PRIVATE = Path(os.environ.get("AGENTKENNEL_PRIVATE_VALUES")
               or Path.home() / "pr" / "bin" / "var" / "ak-private-values.json")
SKIP_DIRS = {"__pycache__", "data", "public", "sites", "build", ".pytest_cache"}


def _candidates():
    """What gets published: the files git tracks (a live server's guests/disks and other
    runtime data, often not even readable, are not the module). Outside git: every file."""
    try:
        out = subprocess.run(["git", "-C", str(GUESTS), "ls-files", "-z", "--", "."],
                             capture_output=True, check=True).stdout
        return sorted(GUESTS / f for f in out.decode().split("\0") if f)   # relative to GUESTS
    except (OSError, subprocess.CalledProcessError):
        return sorted(GUESTS.rglob("*"))


def files():
    for p in _candidates():
        if p.is_file() and not SKIP_DIRS & set(p.relative_to(GUESTS).parts) \
                and p.name != ".env" and p != Path(__file__).resolve():
            yield p


def private_hits(text, values):
    """How many of the private values are in the text (whole words, or anywhere)."""
    low = text.lower()
    return (sum(v.lower() in low for v in values["anywhere"])
            + sum(bool(re.search(rf"\b{re.escape(w.lower())}\b", low)) for w in values["words"]))


def test_private_values_are_found():
    values = {"anywhere": ["192.0.2.7", "acme-shop"], "words": ["ann"]}
    assert private_hits("Ann asked about ACME-shop at 192.0.2.7", values) == 3
    assert private_hits("annual report", values) == 0


def test_nothing_of_one_server_is_left():
    found = []
    for p in files():
        low = p.read_text(encoding="utf-8", errors="replace").lower()
        found += [f"{p.relative_to(GUESTS)}: {w}" for w in FORBIDDEN if w.lower() in low]
    assert not found, "\n".join(found)


def test_nothing_from_the_private_list_is_left():
    if not PRIVATE.is_file():
        why = f"NOT CHECKED for private values: there is no list at {PRIVATE} (it is on the first server only)"
        warnings.warn(why)
        pytest.skip(why)
    values = json.loads(PRIVATE.read_text())
    found = [str(p.relative_to(GUESTS)) for p in files()          # the file only, never the value
             if private_hits(p.read_text(encoding="utf-8", errors="replace"), values)]
    assert not found, "a private value is in: " + ", ".join(found)
