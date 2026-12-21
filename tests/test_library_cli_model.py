"""A terminal comes back on its own model, not on whoever typed /model last.

21.12.2026: the owner had Social switched to Opus; `/model opus` there answered "saved as
your default for new sessions" and turned the shared ~/.claude/settings.json from fable to
opus. The dashboard launches a bare `--resume`, so the CEO terminal (on Fable) would come
back on Opus at its next load. Like the effort, the model the terminal ended at is read
from its transcript (newest evidence: a /model command's output, else the model its last
reply ran on) and passed as --model when it differs from the saved default. Same family as
the default, or nothing known: no flag, the launch stays a bare --resume."""
import json

from tests.test_library_cli import U1, _mod
from tests.test_library_cli_effort import CWD, cmd_out, dumps, prompt, write_transcript


def reply_on(model, sidechain=False):
    return dumps({"parentUuid": "p", "isSidechain": sidechain, "type": "assistant",
                  "message": {"model": model, "role": "assistant",
                              "content": [{"type": "text", "text": "ok"}]},
                  "uuid": "r", "sessionId": U1})


def launch(tmp_path, lines, default):
    m = _mod()
    home, _ = write_transcript(tmp_path, lines)
    if default is not None:
        s = tmp_path / "h" / ".claude" / "settings.json"
        s.write_text(json.dumps({"model": default, "effortLevel": "high"}))
    e = {"id": "aaaaaaaa", "uuid": U1, "name": "x", "cwd": CWD}
    return m.pane_argv(e, home=home, claude_bin="/opt/claude")


def model_flag(argv):
    return argv[argv.index("--model") + 1] if "--model" in argv else None


def test_ended_on_fable_comes_back_on_fable_when_the_default_is_opus(tmp_path):
    argv = launch(tmp_path, [prompt("hi"), reply_on("claude-fable-5-2")], "opus")
    assert model_flag(argv) == "claude-fable-5-2"


def test_ended_on_opus_comes_back_on_opus_when_the_default_is_fable(tmp_path):
    argv = launch(tmp_path, [prompt("hi"), reply_on("claude-opus-5-6")], "fable")
    assert model_flag(argv) == "claude-opus-5-6"


def test_same_family_as_the_default_no_flag(tmp_path):
    assert model_flag(launch(tmp_path, [reply_on("claude-opus-5-6")], "opus")) is None
    assert model_flag(launch(tmp_path, [reply_on("claude-opus-5-6")], "claude-opus-5-6")) is None


def test_no_default_saved_or_no_reply_no_flag(tmp_path):
    assert model_flag(launch(tmp_path, [reply_on("claude-fable-5-2")], None)) is None
    assert model_flag(launch(tmp_path, [prompt("hi")], "opus")) is None


def test_a_model_command_after_the_last_reply_wins(tmp_path):
    lines = [reply_on("claude-opus-5-6"), cmd_out("Set model to `Fable 5.2`")]
    assert model_flag(launch(tmp_path, lines, "opus")) == "fable"


def test_one_m_context_is_kept(tmp_path):
    lines = [cmd_out("Set model to \x1b[1mFable 5.2 (1M context)\x1b[22m"),
             reply_on("claude-fable-5-2")]
    assert model_flag(launch(tmp_path, lines, "opus")) == "claude-fable-5-2[1m]"


def test_a_subagents_or_synthetic_reply_is_not_the_terminals_model(tmp_path):
    lines = [reply_on("claude-fable-5-2"), reply_on("claude-opus-5-6", sidechain=True),
             reply_on("<synthetic>")]
    assert model_flag(launch(tmp_path, lines, "opus")) == "claude-fable-5-2"


def test_a_strange_model_string_is_never_passed(tmp_path):
    for bad in ["claude-x; rm -rf /", "$(id)", "--dangerous", "a b"]:
        assert model_flag(launch(tmp_path, [reply_on(bad)], "opus")) is None, bad


def test_only_on_resume(tmp_path):
    m = _mod()
    e = {"id": "aaaaaaaa", "uuid": U1, "name": "x", "cwd": CWD}
    s = tmp_path / "h2" / ".claude"
    s.mkdir(parents=True)
    (s / "settings.json").write_text(json.dumps({"model": "opus"}))
    argv = m.pane_argv(e, home=str(tmp_path / "h2"), claude_bin="/opt/claude")
    assert "--session-id" in argv and "--model" not in argv
