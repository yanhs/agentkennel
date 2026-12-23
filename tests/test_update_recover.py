"""An update whose process was killed (a reboot, no memory left) is finished or taken back by the
next run of the once-a-minute job. Before 23.12.2026 nobody did: a new version that didn't start
stayed in place after a reboot, and "an update is running already" refused every later one."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.test_update_apply import Fake, env, version_of  # noqa: F401  (env: a fixture)
from tests.update_fixtures import git
from updater import apply as A
from updater import install as I
from updater import recover as R
from updater import state as S


REPO = Path(__file__).resolve().parents[1]


class Killed(BaseException):
    """What kill -9 looks like from inside: nothing after it runs."""


def killed_at(d, where, f=None):
    """An update to v2.8.0 stopped dead in the step `where`."""
    deps = (f or Fake()).deps()

    def die(*a, **k):
        raise Killed()
    if where in ("setup", "restart", "healthy"):
        deps[where] = die
        with pytest.raises(Killed):
            A.update(str(d), "v2.8.0", deps=deps)
    else:                                             # inside backup.make / install.move_to
        mod, name = {"backup": (A.backup, "make"), "code": (A.install, "move_to")}[where]
        with pytest.MonkeyPatch.context() as m:
            m.setattr(mod, name, die)
            with pytest.raises(Killed):
                A.update(str(d), "v2.8.0", deps=deps)
    p = S.update_dir(d) / S.JOB
    assert S.read(p)["state"] == "running"            # what the panel would find
    return p


def last(d):
    return S.read(S.update_dir(d) / S.LAST)


@pytest.mark.parametrize("where", ["code", "setup", "restart", "healthy"])
def test_a_version_that_does_not_start_is_taken_back(env, where):
    _, d, home = env
    old = I.head(str(d))
    job = killed_at(d, where)
    (home / ".claude" / "settings.json").write_text('{"v": "changed by the setup"}')
    f = Fake(healthy=lambda v: v == "2.7.2")
    r = R.recover(str(d), deps=f.deps())
    assert r["state"] == "rolled-back" and version_of(d) == "2.7.2"
    assert I.head(str(d)) == old and I.branch(str(d)) == "master"
    assert json.loads((home / ".claude" / "settings.json").read_text()) == {"v": "old"}
    assert "interrupted" in r["error"] and last(d)["state"] == "rolled-back"
    assert S.read(job)["state"] == "rolled-back" and "restart" in f.calls
    assert R.recover(str(d), deps=f.deps()) is None                       # once


@pytest.mark.parametrize("where", ["restart", "healthy"])
def test_a_version_that_runs_is_kept(env, where):
    _, d, _ = env
    killed_at(d, where)
    r = R.recover(str(d), deps=Fake().deps())
    assert r["state"] == "done" and version_of(d) == "2.8.0" and last(d)["to"] == "2.8.0"


def test_stopped_before_the_code_changed_is_only_said(env):
    _, d, _ = env
    killed_at(d, "backup")
    f = Fake()
    r = R.recover(str(d), deps=f.deps())
    assert r["state"] == "refused" and "restart" not in f.calls and version_of(d) == "2.7.2"


def test_an_update_at_work_is_left_alone(env):
    _, d, _ = env
    p = killed_at(d, "healthy")
    with open(p.parent / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert R.recover(str(d), deps=Fake().deps()) is None
    assert S.read(p)["state"] == "running"


def test_one_only_just_asked_for_is_given_time(env):
    _, d, _ = env
    p = S.update_dir(d) / S.JOB
    S.write(p, {"state": "starting", "to": "2.8.0", "from": "2.7.2", "started": time.time(), "steps": []})
    assert R.recover(str(d), deps=Fake().deps()) is None
    S.write(p, {"state": "starting", "to": "2.8.0", "from": "2.7.2", "started": time.time() - 999, "steps": []})
    assert R.recover(str(d), deps=Fake().deps())["state"] == "refused"


def test_git_stopped_in_the_middle_of_a_move(env):
    _, d, _ = env
    killed_at(d, "setup")
    (d / ".git" / "index.lock").write_text("")           # left by the killed git
    os.utime(d / ".git" / "index.lock")
    (d / "web" / "version.json").write_text("half")       # a file written half
    r = R.recover(str(d), deps=Fake(healthy=lambda v: v == "2.7.2").deps())
    assert r["state"] == "rolled-back" and version_of(d) == "2.7.2"
    assert not I.git(str(d), "status", "--porcelain", "--untracked-files=no")


def test_a_job_written_by_an_older_updater(env):
    """v2.10.1's job.json has no plan and no commit: the backup knows the commit."""
    _, d, _ = env
    p = killed_at(d, "healthy")
    j = S.read(p)
    j.pop("plan", None)
    S.write(p, j)
    seen = []
    deps = {**Fake(healthy=lambda v: v == "2.7.2").deps(), "plan": lambda: seen.append(1) or {"cmd": "true"}}
    assert R.recover(str(d), deps=deps)["state"] == "rolled-back" and seen


def test_nothing_to_do_costs_nothing(env):
    _, d, _ = env
    assert R.recover(str(d), deps=Fake().deps()) is None
    assert not (S.update_dir(d) / S.JOB).exists()


def test_an_install_put_right_by_hand_since_is_not_taken_back(env):
    _, d, _ = env
    killed_at(d, "healthy")
    git(d, "commit", "-q", "--allow-empty", "-m", "moved on by hand")
    f = Fake(healthy=lambda v: v == "2.7.2")
    r = R.recover(str(d), deps=f.deps())
    assert r["state"] == "refused" and "by hand" in r["error"] and "restart" not in f.calls
    assert version_of(d) == "2.8.0"


def test_the_minute_job_recovers_even_when_the_rest_of_it_is_broken(tmp_path):
    """The new version may be broken anywhere; the recovery comes before the job's other imports."""
    d = tmp_path / "ak"
    (d / "updater").mkdir(parents=True)
    shutil.copy(REPO / "idle_reaper.py", d)
    (d / "library.py").write_text("raise SystemExit('this version is broken')")
    (d / "updater" / "__init__.py").write_text("")
    (d / "updater" / "recover.py").write_text("def main(install_dir):\n    print('recovered', install_dir)\n")
    r = subprocess.run([sys.executable, "idle_reaper.py"], cwd=d, capture_output=True, text=True, timeout=30)
    assert f"recovered {d}" in r.stdout


def test_install_sh_run_since_is_not_taken_back(env, monkeypatch, tmp_path):
    """The advice for a stuck update is install.sh: it puts the same release in place by itself."""
    _, d, _ = env
    killed_at(d, "setup")
    rec = tmp_path / "install.env"
    rec.write_text(f"AGENTKENNEL_DIR={d}\n")
    monkeypatch.setenv("AGENTKENNEL_CONF", str(rec))
    f = Fake(healthy=False)
    r = R.recover(str(d), deps=f.deps())
    assert r["state"] == "refused" and "by hand" in r["error"] and "restart" not in f.calls
    assert version_of(d) == "2.8.0"


def test_stopped_in_the_setup_of_a_version_that_already_runs(env):
    """A reboot started it: the setup is done again and it stays."""
    _, d, _ = env
    killed_at(d, "setup")
    f = Fake(healthy=lambda v: v == "2.8.0")
    r = R.recover(str(d), deps=f.deps())
    assert r["state"] == "done" and version_of(d) == "2.8.0"
    assert "setup: guard hooks" in [s["step"] for s in r["steps"]]
