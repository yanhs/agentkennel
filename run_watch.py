"""A job that runs every minute says once that it keeps failing, and once that it works again.

Without it the errors of idle_reaper.py went only to its log, which nobody reads: terminals
would stay in memory until the server ran out of it (23.12.2026).
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback

AFTER = 5       # failed runs in a row before anyone is told: a busy minute is not a failure


def _count(path: str) -> int:
    try:
        with open(path) as f:
            return int(json.load(f)["fails"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def _write(path: str, fails: int) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump({"fails": fails}, f)
    os.replace(path + ".tmp", path)


def owner_message(text: str) -> bool:
    """To the owner's Telegram, or to TG_NOTICES_FALLBACK_CMD (a notifications bot) if set."""
    import tg_lead
    import tg_tell
    cmd = tg_tell.setting("TG_NOTICES_FALLBACK_CMD")
    if cmd and tg_lead._fallback(cmd, text):
        return True
    token, owner, base = tg_tell.settings()
    return bool(token and owner and tg_tell.send(token, owner, text, base) is not None)


def run(job, path: str, broken: str, fixed: str, tell=owner_message, after: int = AFTER) -> int:
    """Run job(); the exit code. The log gets the first error of a row whole, then the one
    that is reported. A message Telegram did not take is tried again at the next run."""
    fails = _count(path)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        job()
    except Exception as ex:  # noqa: BLE001 — every failure of the job counts
        what = f"{type(ex).__name__}: {str(ex)[:200]}"
        if fails == 0:
            print(f"{stamp} failed:\n{traceback.format_exc()}", file=sys.stderr)
        fails += 1
        if fails == after:
            print(f"{stamp} failed {after} times in a row: {what}", file=sys.stderr)
            if not _safely(tell, f"⚠️ {broken} ({what})"):
                fails -= 1
        _write(path, min(fails, after))
        return 1
    if fails >= after and not _safely(tell, f"✅ {fixed}"):
        return 0                    # keep the count: say it at the next run
    if fails:
        print(f"{stamp} works again")
        _write(path, 0)
    return 0


def _safely(tell, text: str) -> bool:
    try:
        return bool(tell(text))
    except Exception as ex:  # noqa: BLE001
        print(f"run_watch: not told: {type(ex).__name__}", file=sys.stderr)
        return False
