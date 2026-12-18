"""A terminal's transcript, read as it grows.

18.12.2026 the owner: "in Telegram little arrives compared with the terminal". The bridge read
only the last 1 MB of the transcript on every look; an agent that looks at screenshots writes
megabytes of images in one turn, so that 1 MB held six assistant records and the final reply
kept only the agent's last text. Now a transcript is read once (a big tail), then only the
bytes added since, and the parsed records are kept."""
from __future__ import annotations

import os
import threading

FIRST_TAIL = 48_000_000     # bytes read the first time a transcript is looked at
KEEP = 4000                 # parsed records kept per transcript (newest)


class Reader:
    """records(path) -> the parsed records of `path`, oldest first. `parse(raw_line)` turns
    one line into a record or None (only assistant lines are passed to it)."""

    def __init__(self, parse, first_tail: int = FIRST_TAIL, keep: int = KEEP):
        self._parse, self._first, self._keep = parse, first_tail, keep
        self._files: dict[str, dict] = {}
        self._lock = threading.Lock()

    def records(self, path: str | None) -> list[dict]:
        if not path:
            return []
        with self._lock:
            try:
                st = os.stat(path)
                f = self._files.get(path)
                if f is None or f["ino"] != st.st_ino or st.st_size < f["off"]:
                    f = self._files[path] = {"ino": st.st_ino, "off": 0, "rest": b"", "recs": []}
                    if st.st_size > self._first:
                        f["off"], f["skip"] = st.st_size - self._first, True
                if st.st_size > f["off"]:
                    with open(path, "rb") as fh:
                        fh.seek(f["off"])
                        data = fh.read(st.st_size - f["off"])
                    f["off"] += len(data)
                    self._take(f, data)
            except OSError:
                return []
            return list(f["recs"])

    def _take(self, f: dict, data: bytes) -> None:
        data = f["rest"] + data
        lines = data.split(b"\n")
        f["rest"] = lines.pop()                    # an unfinished last line waits for the rest
        if f.pop("skip", False) and lines:
            lines = lines[1:]                      # a tail starts mid-line
        for raw in lines:
            if b'"assistant"' not in raw:
                continue
            r = self._parse(raw)
            if r is not None:
                f["recs"].append(r)
        if len(f["recs"]) > self._keep:
            del f["recs"][:-self._keep]
