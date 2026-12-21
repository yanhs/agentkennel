"""install.sh for a stranger, first try (fresh-eyes install test, 21.12.2026).

  * no systemd (a container, LXC, old WSL): stop in the first check, before anything on
    the machine changes, and point at the Docker sandbox;
  * run as root (Hetzner / DigitalOcean / Vultr give you root): OFFER to create a user with
    sudo — only on an explicit yes typed at the terminal; no terminal or any other answer
    keeps the old refusal; never a passwordless sudo.

Same sandbox as tests/test_install_sh.py: every command is a recording shim, nothing real
runs. The answer to a question comes from AGENTKENNEL_TTY (a file instead of /dev/tty).
"""
from __future__ import annotations

import pytest

from tests.test_install_sh import BASH, SHIM, box, changes  # noqa: F401  (box: fixture)


def shim(b, name, body="exit 0"):
    b._exe(b.bin / name, SHIM.format(bash=BASH, name=name, body=body))


def root_box(b, answer=None, missing_user="deck"):
    """root, with useradd / passwd recording shims and no user `missing_user` yet."""
    shim(b, "useradd")
    shim(b, "passwd")
    shim(b, "usermod")
    shim(b, "getent", f'case "$*" in "passwd {missing_user}") exit 2;; esac\n'
                      'echo "tester:x:1000:1000::$HOME:/bin/bash"')
    extra = {"FAKE_UID": "0"}
    if answer is not None:
        tty = b.root / "tty"
        tty.write_text(answer)
        extra["AGENTKENNEL_TTY"] = str(tty)
    return extra


def created(b):
    return [c for c in b.calls() if c.split(" ", 1)[0] in ("useradd", "adduser", "passwd",
                                                           "usermod")]


def sudoers_touched(b):
    return [c for c in b.calls() if "sudoers" in c or "NOPASSWD" in c]


# ── #3: no systemd → stop before any change ───────────────────────────────────────
def test_no_systemd_stops_before_any_change(box):
    r = box.run("", AGENTKENNEL_SYSTEMD_RUN=box.root / "no-systemd")
    assert r.returncode != 0
    out = r.stdout + r.stderr
    assert "systemd" in out
    assert "docker compose up -d" in out            # the way that works here
    assert changes(box.calls()) == [], changes(box.calls())
    assert not any((box.root / "systemd").iterdir())


def test_no_systemd_also_stops_check(box):
    r = box.run("--yes --check", AGENTKENNEL_SYSTEMD_RUN=box.root / "no-systemd")
    assert r.returncode != 0
    assert "preflight ok" not in r.stdout


def test_no_systemd_as_root_creates_no_user(box):
    extra = root_box(box, "y\n\n")
    r = box.run("", AGENTKENNEL_SYSTEMD_RUN=box.root / "no-systemd", **extra)
    assert r.returncode != 0
    assert created(box) == [] and changes(box.calls()) == []


def test_with_systemd_the_check_passes(box):
    r = box.run("--yes --check")                    # the box has a systemd marker
    assert r.returncode == 0, r.stdout + r.stderr
    assert "preflight ok" in r.stdout


# ── #2: root → offer a user, only on yes ──────────────────────────────────────────
@pytest.mark.parametrize("answer", ["y\n\n", "yes\n\n", "Y\n\n"])
def test_root_yes_creates_a_sudo_user_and_says_how_to_go_on(box, answer):
    r = box.run("", **root_box(box, answer))
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    made = created(box)
    add = [c for c in made if c.startswith(("useradd ", "adduser "))]
    assert len(add) == 1 and add[0].endswith(" deck") and "sudo" in add[0], made
    assert "passwd deck" in made, made              # a password for sudo: never passwordless
    assert sudoers_touched(box) == []
    assert "su - deck" in out
    # nothing else of the install ran as root
    assert not [c for c in box.calls() if c.split(" ", 1)[0] in
                ("apt-get", "systemctl", "npm", "git", "python3")]


def test_root_yes_with_a_chosen_name(box):
    r = box.run("", **root_box(box, "y\nann\n", missing_user="ann"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert any(c.startswith("useradd ") and c.endswith(" ann") for c in created(box))
    assert "su - ann" in r.stdout + r.stderr


def test_root_bad_name_creates_nothing(box):
    r = box.run("", **root_box(box, "y\nroot; rm -rf /\n"))
    assert r.returncode != 0
    assert created(box) == []


def test_root_existing_user_is_not_touched(box):
    extra = root_box(box, "y\n\n", missing_user="nobody-else")     # deck exists
    r = box.run("", **extra)
    assert created(box) == []
    assert "su - deck" in r.stdout + r.stderr


@pytest.mark.parametrize("answer", ["n\n", "\n", "", "maybe\n"])
def test_root_any_other_answer_keeps_the_refusal(box, answer):
    r = box.run("", **root_box(box, answer))
    assert r.returncode != 0
    out = r.stdout + r.stderr
    assert "AGENTKENNEL_ALLOW_ROOT=1" in out and "su - deck" in out   # the old ready commands
    assert created(box) == [] and changes(box.calls()) == []


def test_root_without_a_terminal_keeps_the_refusal(box):
    extra = root_box(box)
    extra["AGENTKENNEL_TTY"] = str(box.root / "no-tty")             # /dev/tty not readable
    r = box.run("", **extra)
    assert r.returncode != 0
    out = r.stdout + r.stderr
    assert "AGENTKENNEL_ALLOW_ROOT=1" in out
    assert "[y/N]" not in out                                       # nobody was asked
    assert created(box) == [] and changes(box.calls()) == []


@pytest.mark.parametrize("flags", ["--yes", "--check", "--uninstall"])
def test_root_never_asks_with_yes_check_or_uninstall(box, flags):
    r = box.run(flags, **root_box(box, "y\n\n"))
    assert r.returncode != 0
    assert created(box) == []
