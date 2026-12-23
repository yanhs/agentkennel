"""Which Docker a guest lives in (docs/guests-off-root.md, step 2).

"main" is the server's Docker, where every guest was until 2.12. "guests" is a second one for
sandboxes only (guests/install.sh --second-docker): there the sandbox's root is user 1000000 on
the server, an ordinary number without rights. The registry says it (`"docker": "guests"`), and
every docker command about a guest goes through argv(), so nobody else has to know."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

SOCK = "/run/docker-guests.sock"
SHIFT = 1_000_000                     # and as many numbers: net/second-docker.sh writes the same
NET = {"main": "172.31.250", "guests": "172.31.251"}
OWN = "agentkennel-guest-own"         # a guest's own system: guests/keep.py
REGISTRY = Path(__file__).resolve().parent / "turnstile" / "data" / "sandboxes.json"

_WHOSE = re.compile(r"(?<![\w-])(?:sbx-|" + OWN + r":)([a-z0-9][a-z0-9-]*)")
_now: Dict[str, str] = {}             # a guest being made or moved: the registry doesn't say it yet


def ready() -> bool:
    return Path(SOCK).is_socket()


def put(name: str, place: Optional[str]) -> None:
    """From here on this guest is asked for in that Docker; None: where the registry says."""
    _now.pop(name, None)
    if place:
        _now[name] = place


def forget() -> None:
    _now.clear()


def registry() -> dict:
    try:
        return json.loads(REGISTRY.read_text())
    except (OSError, ValueError):
        return {}


def of(name: str, reg: dict) -> str:
    return _now.get(name) or (reg.get(name) or {}).get("docker") or "main"


def on(place: str, words: List[str]) -> List[str]:
    return [words[0], "-H", f"unix://{SOCK}", *words[1:]] if place == "guests" else list(words)


def argv(words: List[str], reg: Optional[dict] = None) -> List[str]:
    """["docker", ...] for the Docker of the first guest it names; anything else as it is."""
    reg = registry() if reg is None else reg
    known = set(reg) | set(_now)
    for word in words[1:]:
        m = _WHOSE.search(str(word))
        if m:
            name = m.group(1)                       # sbx-anna, sbx-anna-work, own:anna-<time>
            while name not in known and "-" in name:
                name = name.rsplit("-", 1)[0]
            return on(of(name, reg), words)
    return list(words)


def choose(asked: Optional[str], disk_gb: int) -> str:
    """Where a new guest goes: the second Docker when there is one."""
    if asked == "guests" and not ready():
        raise SystemExit("there is no second Docker here: guests/install.sh --second-docker")
    if asked == "guests" and not disk_gb:
        raise SystemExit("in the second Docker a guest needs a disk of its own (not --disk-gb 0)")
    return asked or ("guests" if ready() and disk_gb else "main")


def have_image(tag: str, place: str) -> None:
    """That image in that Docker; the server's own one is where images are built."""
    if place == "main":
        return
    if subprocess.run(on(place, ["docker", "image", "inspect", "-f", "{{.Id}}", tag]),
                      capture_output=True, text=True).returncode:
        copy_image(tag, "main", place)


def copy_image(tag: str, src: str, dst: str) -> None:
    """From one Docker straight into the other: no file in between."""
    out = subprocess.Popen(on(src, ["docker", "save", tag]), stdout=subprocess.PIPE)
    r = subprocess.run(on(dst, ["docker", "load", "-q"]), stdin=out.stdout, capture_output=True, text=True)
    out.stdout.close()
    if out.wait() or r.returncode:
        raise RuntimeError(f"the image {tag} was not passed over: {(r.stderr or 'docker save failed').strip()[-300:]}")
