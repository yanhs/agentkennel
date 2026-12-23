"""An install over a ~/.claude that is already in use, and its uninstall (23.12.2026, an outside
reading: the board hook blocked every session's first edit, and --uninstall left CLAUDE.md
pointing at a deleted tracker.py).

- the hooks act only in the panel's own terminals (AGENTKENNEL_SESSION is set there);
- uninstall takes out everything the installer wrote; what was there before is byte for byte
  the same; what the person changed since stays."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "hooks"))
import install_guards as G  # noqa: E402

SETTINGS = '{"model":"opus",\n    "permissions": {"allow": ["Bash(ls:*)"]},  "note": "caf\u00e9",\n' \
           ' "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "my-hook"}]}], "Stop": []}}'
CLAUDE = "# My rules\r\n\r\n- tabs, not spaces\n- caf\u00e9"          # no newline at the end


@pytest.fixture
def home(tmp_path):
    (tmp_path / ".claude").mkdir()
    return tmp_path


def run(home, *extra):
    c = home / ".claude"
    return G.main(["--settings", str(c / "settings.json"), "--claude-md", str(c / "CLAUDE.md"),
                   "--tracker-state", str(home / "state.json"), "--services-dir", str(home / "projects/.services"),
                   "--backup-dir", str(home / "before"), *extra])


def files(home):
    return {str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*")) if p.is_file()}


def test_over_files_of_ones_own_and_back_byte_for_byte(home):
    (home / ".claude/settings.json").write_bytes(SETTINGS.encode())
    (home / ".claude/CLAUDE.md").write_bytes(CLAUDE.encode())
    was = files(home)
    run(home)
    run(home)                                                   # an upgrade: once more
    now = json.loads((home / ".claude/settings.json").read_text())
    assert now["model"] == "opus" and "my-hook" in json.dumps(now)
    assert (home / ".claude/CLAUDE.md").read_bytes().startswith(CLAUDE.encode())
    run(home, "--remove")
    assert files(home) == was


def test_over_nothing_and_back_to_nothing(home):
    run(home)
    assert len(files(home)) == 2
    run(home, "--remove")
    assert files(home) == {}


def test_what_the_person_changed_since_stays(home):
    (home / ".claude/settings.json").write_text(SETTINGS)
    (home / ".claude/CLAUDE.md").write_text(CLAUDE)
    run(home)
    s, m = home / ".claude/settings.json", home / ".claude/CLAUDE.md"
    d = json.loads(s.read_text())
    d["model"] = "sonnet"
    s.write_text(json.dumps(d))
    m.write_text(m.read_text() + "\n## Later\nmine too\n")
    run(home, "--remove")
    d = json.loads(s.read_text())
    assert d["model"] == "sonnet" and "guard_" not in json.dumps(d) and "my-hook" in json.dumps(d)
    left = m.read_text()
    assert "tabs, not spaces" in left and "mine too" in left and "agentkennel" not in left.lower()


def test_a_rules_file_of_ours_with_additions_keeps_the_additions(home):
    run(home)
    m = home / ".claude/CLAUDE.md"
    m.write_text(m.read_text() + "\n## Mine\nkeep me\n")
    run(home, "--remove")
    assert m.read_text().strip() == "## Mine\nkeep me"


def test_no_backup_from_an_earlier_release_still_leaves_nothing_of_ours(home):
    (home / ".claude/CLAUDE.md").write_text(CLAUDE + "\n")
    (home / ".claude/settings.json").write_text(SETTINGS)
    run(home)
    for p in (home / "before").iterdir():
        p.unlink()
    run(home, "--remove")
    assert (home / ".claude/CLAUDE.md").read_text().strip() == CLAUDE.replace("\r\n", "\n").strip()
    assert G.same_settings(json.loads((home / ".claude/settings.json").read_text()), json.loads(SETTINGS))


def test_a_linked_settings_file_stays_a_link(home):
    real = home / "dotfiles.json"
    real.write_text("{}")
    (home / ".claude/settings.json").symlink_to(real)
    run(home)
    assert (home / ".claude/settings.json").is_symlink() and "guard_" in real.read_text()


def _first_edit(home, session):
    """Every PreToolUse command for Edit, as Claude Code runs them."""
    d = json.loads((home / ".claude/settings.json").read_text())
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTKENNEL_", "AGENTDECK_"))}
    env.update(HOME=str(home), TMPDIR=str(home), AGENTKENNEL_BOARD_MARKS=str(home / "marks"))
    if session:
        env["AGENTKENNEL_SESSION"] = session
    ev = json.dumps({"tool_name": "Edit", "session_id": "s1", "tool_input": {"file_path": "/srv/app/x.py"}})
    codes = [subprocess.run(["sh", "-c", h["command"]], input=ev, text=True, capture_output=True, env=env).returncode
             for g in d["hooks"]["PreToolUse"] if "Edit" in g.get("matcher", "") for h in g["hooks"]]
    assert codes
    return max(codes)


def test_the_hooks_act_only_in_the_panels_terminals(home):
    run(home)
    assert _first_edit(home, "") == 0, "a plain claude session is not touched"
    assert _first_edit(home, "aaaa1111") == 2, "a panel terminal goes to the board first"


def test_everywhere_is_a_choice(home):
    run(home, "--everywhere")
    assert _first_edit(home, "") == 2
    run(home)
    assert _first_edit(home, "") == 0
