"""An update that was stopped dead (kill -9, a reboot, no memory left): finished or taken back.

The updater holds <update dir>/.lock while it works, and the kernel lets go of it with the
process. So job.json that says "running" with a free lock is an update nobody works on. The
once-a-minute job (idle_reaper.py, a program of its own: it runs when the new panel doesn't)
calls recover():

  stopped before the code changed        nothing to undo: said, and the button works again
  during the setup, restart or check     the panel is restarted; if the new version answers it stays
  anywhere else, or it doesn't answer    rolled back, like any failed update

The lock is held meanwhile. Stopped again, the next minute starts over."""
from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from pathlib import Path

if __package__ in (None, ""):                       # python3 updater/recover.py
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from updater import apply, install, services, setup_steps, state  # noqa: E402

START_GRACE = 120                  # s: a job asked for this recently may not have begun
WHY = "the update was interrupted (the machine restarted, or its process was stopped)"
UNIT = ("system", "agentkennel-status.service")      # install.sh's, when the job names none


def unfinished(udir):
    """job.json of an update that has begun and not ended, else None (one small file read)."""
    job = state.read(Path(udir) / state.JOB)
    return job if isinstance(job, dict) and job.get("state") in ("starting", "running") else None


def at_work(udir):
    """An updater holds the lock."""
    try:
        with open(Path(udir) / ".lock") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _plan():
    p = apply.plan_for(None)
    return p if p.get("cmd") or p.get("units") else {"units": services.panel_units(UNIT)}


def _unlock_git(install_dir, since):
    """The lock a killed git left; no updater is at work, and it is not older than the update."""
    p = Path(install_dir) / ".git" / "index.lock"
    try:
        if p.stat().st_mtime >= since:
            p.unlink()
    except OSError:
        pass


def _undo_half_a_move(install_dir):
    """Tracked files as the commit has them: the update's own checks refused to start with any
    changed, so what differs now is git's half-done work."""
    install.git(install_dir, "reset", "-q", "--hard", "HEAD")


def _as_it_was_left(install_dir, d, meta):
    """The clone is at the commit before or after the move, and install.sh has not run since.
    Otherwise somebody has put the install right (or moved on), and taking it back would undo
    their work."""
    if setup_steps.recorded_at() > (d.get("started") or 0):
        return False
    try:
        here = install.head(install_dir)
        return here == meta["head"] or here == install.git(install_dir, "rev-parse", f"{d.get('tag')}^{{commit}}")
    except install.GitError:
        return False


def recover(install_dir, deps=None):
    """The result (also in last.json), or None when there is nothing to do."""
    install_dir = os.path.abspath(install_dir)
    udir = state.update_dir(install_dir)
    if not unfinished(udir):
        return None
    with open(udir / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None
        d = unfinished(udir)                        # again: it may have ended before the lock
        if not d or (d["state"] == "starting" and time.time() - (d.get("started") or 0) < START_GRACE):
            return None
        return _finish(install_dir, udir, d, {**apply.DEFAULTS, "plan": _plan, **(deps or {})})


def _finish(install_dir, udir, d, dp):
    home = os.environ.get("HOME") or os.path.expanduser("~")
    job = apply.Job.again(udir, d)
    try:
        meta = json.loads((Path(d["backup"]) / "meta.json").read_text()) if d.get("backup") else None
    except (OSError, ValueError):
        meta = None
    if not meta:                                    # the backup is made before anything changes
        d.update(state="refused", error=WHY)
        return apply.finish(job, install_dir, udir, dp)
    if not _as_it_was_left(install_dir, d, meta):
        d.update(state="refused", error=WHY + "; the install was changed by hand since, so it stays as it is")
        return apply.finish(job, install_dir, udir, dp)
    plan = d.get("plan") or dp["plan"]()
    step = d.get("stopped_at") or d.get("step")
    d["stopped_at"] = step
    def answers(timeout):
        return dp["healthy"](apply.health_url(), d["to"], timeout=timeout)

    set_up = step in ("restart", "health check")
    if step == "setup" and answers(0)[0]:           # it runs already (a reboot started it)
        steps = dp["setup"](install_dir)
        for s in steps:
            job.done(f"setup: {s.get('step')}", bool(s.get("ok")), s.get("detail", ""))
        set_up = all(s.get("ok") for s in steps)
    if set_up:
        ok, how = dp["restart"](plan)
        if ok:
            ok, how = answers(apply.health_timeout())
        job.done("after the interruption", ok, how)
        if ok:
            d["state"] = "done"
            return apply.finish(job, install_dir, udir, dp)
    d["error"] = WHY
    job.step(step)
    try:
        _unlock_git(install_dir, d.get("started") or 0)
        _undo_half_a_move(install_dir)
    except install.GitError as e:
        job.done("git", False, e)
    ctx = {"moved": True, "restarted": True, "backup": d["backup"], "old": meta["head"], "branch": meta["branch"]}
    apply._rollback(job, ctx, dp, install_dir, home, plan, d["from"])
    return apply.finish(job, install_dir, udir, dp)


def main(install_dir=None):
    r = recover(install_dir or str(Path(__file__).resolve().parent.parent))
    if r:
        print(json.dumps({k: r.get(k) for k in ("state", "from", "to", "error", "stopped_at")}), flush=True)


if __name__ == "__main__":
    main()
