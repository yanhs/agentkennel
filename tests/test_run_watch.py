"""The minute job that unloads idle terminals: tells once when it keeps failing, once when it
works again, and writes nothing on a minute when nothing happened (23.12.2026)."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import run_watch  # noqa: E402


def bad():
    raise OSError("disk full")


def test_told_once_after_five_failures_and_once_when_it_works(tmp_path):
    said = []
    go = lambda job: run_watch.run(job, str(tmp_path / "s" / "f"), "broken", "fixed",     # noqa: E731
                                   tell=lambda t: said.append(t) or True)
    for _ in range(4):
        assert go(bad) == 1
    assert said == []
    for _ in range(60):
        go(bad)
    assert len(said) == 1 and "broken" in said[0] and "disk full" in said[0]
    for _ in range(3):
        assert go(lambda: None) == 0
    assert len(said) == 2 and "fixed" in said[1]


def test_a_single_bad_minute_is_nobodys_business(tmp_path):
    said = []
    for job in (bad, lambda: None) * 10:
        run_watch.run(job, str(tmp_path / "f"), "b", "f", tell=lambda t: said.append(t) or True)
    assert said == []


def test_a_message_that_did_not_arrive_is_tried_again(tmp_path):
    tries = []

    def tell(t):
        tries.append(t)
        if len(tries) < 3:
            raise OSError("no network")
        return True
    for _ in range(12):
        run_watch.run(bad, str(tmp_path / "f"), "b", "f", tell=tell)
    assert len(tries) == 3


def test_a_quiet_minute_writes_nothing(tmp_path):
    """On a tmux server of its own that does not exist: nothing to unload, nothing in the log."""
    for name in os.listdir(ROOT):
        if name.endswith(".py") or name in ("backend", "updater"):
            (tmp_path / name).symlink_to(ROOT / name)
    # a copy: the script keeps its state beside itself
    (tmp_path / "idle_reaper.py").unlink()
    (tmp_path / "idle_reaper.py").write_text((ROOT / "idle_reaper.py").read_text())
    r = subprocess.run([sys.executable, str(tmp_path / "idle_reaper.py")], cwd=tmp_path,
                       env={**os.environ, "AGENTKENNEL_TMUX_SOCKET": "ak-none-" + tmp_path.name,
                            "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and (r.stdout + r.stderr) == ""
