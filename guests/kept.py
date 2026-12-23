"""Whose files a removed guest's name still has on the server.

`guestctl remove` keeps the guest's disk (guests/disks/<name>.img) or Docker volumes; the name
and the person (Telegram id) go into turnstile/data/kept.json. A new guest under that name gets
the files only when it is the same person, or when the owner says so (add --reuse-files)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, List

import disk


def _load(data: Path) -> dict:
    try:
        d = json.loads((Path(data) / "kept.json").read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save(data: Path, d: dict) -> None:
    f = Path(data) / "kept.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.chmod(0o600)
    tmp.replace(f)


def remember(data: Path, name: str, info: dict) -> None:
    _save(data, {**_load(data), name: {"telegram_id": int(info.get("telegram_id") or 0),
                                       "removed": time.strftime("%Y-%m-%d %H:%M:%S")}})


def forget(data: Path, name: str) -> None:
    d = _load(data)
    if d.pop(name, None) is not None:
        _save(data, d)


def leftovers(name: str, docker: Callable) -> List[str]:
    """The disk and the volumes that name still has."""
    r = docker("volume", "ls", "-q", "--filter", f"name=^sbx-{name}-(claude|sessions|data|work)$", check=False)
    volumes = [v for v in ((r.stdout if r else "") or "").split() if v]
    return ([str(disk.image(name))] if disk.image(name).exists() else []) + volumes


def someone_elses(data: Path, name: str, tid, left: Callable[[str], List[str]]) -> List[str]:
    """What is there of another person (or of nobody knows whom); [] when the name is free."""
    owner = _load(data).get(name, {}).get("telegram_id")
    if owner and str(owner) == str(tid):
        return []
    return left(name)
