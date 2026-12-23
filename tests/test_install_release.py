"""install.sh fetched on its own installs the latest RELEASE, not whatever master is right now,
and checks what it downloads (23.12.2026, a stranger's reading: "runs from master, no checksums").

Real git on local repositories in tmp_path; only the script's functions are run, from a copy.
"""
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def world(tmp_path):
    """A published repository: v1.9.0, then v1.10.0, then a commit nobody released."""
    src = tmp_path / "src"
    src.mkdir()
    git(src, "init", "-q", "-b", "master")
    for text, tag in (("old", "v1.9.0"), ("released", "v1.10.0"), ("unreleased", None)):
        (src / "code.txt").write_text(text)
        git(src, "add", "code.txt")
        git(src, "commit", "-qm", text)
        if tag:
            git(src, "tag", tag)
    git(src, "tag", "v2.0.0-rc1")                 # not a release
    alone = tmp_path / "download"
    alone.mkdir()
    shutil.copy(REPO / "install.sh", alone / "install.sh")

    class World:
        path = src
        dir = tmp_path / "home" / "agentkennel"

        def sh(self, code, **env):
            home = tmp_path / "home"
            home.mkdir(exist_ok=True)
            e = {"PATH": os.environ["PATH"], "HOME": str(home), "AGENTKENNEL_SOURCE_ONLY": "1",
                 "AGENTKENNEL_REPO_URL": str(src), "SUDO": "", "GIT_CONFIG_NOSYSTEM": "1", **env}
            return subprocess.run(["bash", "-c", f'. "{alone}/install.sh"\n{code}'],
                                  capture_output=True, text=True, env=e, timeout=60)

        def code(self):
            return (self.dir / "code.txt").read_text()
    return World()


def test_a_new_install_is_the_latest_release(world):
    r = world.sh("get_repo")
    assert r.returncode == 0, r.stderr
    assert world.code() == "released"             # v1.10.0 is newer than v1.9.0
    assert "v1.10.0" in r.stdout
    assert git(world.dir, "branch", "--show-current") == "master"    # updates move it forward


@pytest.mark.parametrize("how", ["flag", "env"])
def test_master_only_when_asked(world, how):
    r = world.sh("parse_args --master; get_repo") if how == "flag" else \
        world.sh("get_repo", AGENTKENNEL_BRANCH="master")
    assert r.returncode == 0, r.stderr
    assert world.code() == "unreleased"


def test_running_it_again_goes_to_the_new_release_and_no_further(world):
    world.sh("get_repo")
    git(world.path, "tag", "v1.11.0")
    (world.path / "code.txt").write_text("after")
    git(world.path, "commit", "-qam", "after")
    assert world.sh("get_repo").returncode == 0
    assert world.code() == "unreleased"           # what v1.11.0 names


def test_code_newer_than_the_release_is_not_taken_back(world):
    world.sh("get_repo", AGENTKENNEL_BRANCH="master")
    r = world.sh("get_repo")
    assert r.returncode == 0 and world.code() == "unreleased"


def test_no_answer_about_releases_stops_the_install(world):
    r = world.sh("get_repo", AGENTKENNEL_REPO_URL=str(world.path) + "-gone")
    assert r.returncode != 0 and not world.dir.exists()


def test_a_download_with_another_checksum_is_refused(world, tmp_path):
    f = tmp_path / "ttyd"
    f.write_bytes(b"the real one")
    good = hashlib.sha256(b"the real one").hexdigest()
    assert world.sh(f'check_sha "{f}" {good} ttyd').returncode == 0
    f.write_bytes(b"something else")
    for want in (good, '""'):                     # wrong, or no known checksum at all
        r = world.sh(f'check_sha "{f}" {want} ttyd')
        assert r.returncode != 0 and "checksum" in r.stderr


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
@pytest.mark.parametrize("tool", ["ttyd", "caddy"])
def test_nothing_unchecked_is_put_in_place(world, tmp_path, tool, arch):
    """The whole step with a curl that delivers a forged file: `install` never runs."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    marker = tmp_path / "installed"
    (bin_ / "curl").write_text('#!/bin/bash\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && echo forged > "$2"; shift; done\n')
    (bin_ / "install").write_text(f'#!/bin/bash\ntouch "{marker}"\n')
    for name in ("ttyd", "caddy"):                # none installed on this machine, whatever it has
        (bin_ / name).write_text("#!/bin/bash\necho none\n")
    for f in bin_.iterdir():
        f.chmod(0o755)
    r = world.sh(f'DIR="{REPO}" ARCH={arch}\n[ -x /usr/local/bin/{tool} ] && exit 77\ninstall_{tool}',
                 PATH=f"{bin_}:{os.environ['PATH']}")
    if r.returncode == 77:
        pytest.skip(f"{tool} is installed here")
    assert r.returncode != 0 and "checksum" in r.stderr
    assert not marker.exists()
