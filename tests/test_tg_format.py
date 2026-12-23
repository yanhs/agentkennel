"""tg_format: a terminal's screen in Telegram — the request, the answer and the tools look
different (owner 21.12.2026), and nothing in an answer can break the sending."""
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tg_format  # noqa: E402

SCREEN = """Ran 1 shell command
⎿ \xa0$ ls -la /home
one
two
three
four

Bash(git status)
⎿ \xa0On branch dev

All four boxes accept mail. Sent 4 letters, no errors.

- hello@x.com — 43
- design@x.com — 33

Background command "Check pages" completed (exit code 0)

✻ Cogitated for 44s · done 9:51 PM"""


def visible(h: str) -> str:
    """What Telegram shows: the text without tags, entities decoded."""
    return html.unescape(re.sub(r"<[^>]+>", "", h))


def test_kinds_of_lines():
    k = dict((line, kind) for kind, line in tg_format.kinds(SCREEN) if line)
    assert k["Ran 1 shell command"] == "tool"
    assert k["Bash(git status)"] == "tool"
    assert tg_format.kinds("Made 1 scratchpad edit +33, ran 1 shell command")[0][0] == "tool"
    assert k["⎿ \xa0$ ls -la /home"] == "out" and k["three"] == "out"
    assert k["All four boxes accept mail. Sent 4 letters, no errors."] == "text"
    assert k["- hello@x.com — 43"] == "text"
    assert k['Background command "Check pages" completed (exit code 0)'] == "came"
    assert k["✻ Cogitated for 44s · done 9:51 PM"] == "status"


def test_each_kind_has_its_look():
    h = tg_format.html(SCREEN)
    assert "🔧 <code>Ran 1 shell command</code>" in h
    assert "<blockquote expandable>" in h               # a long output folds away
    assert "<blockquote>On branch dev</blockquote>" in h  # a short one just quoted
    assert "<i>✻ Cogitated for 44s · done 9:51 PM</i>" in h
    assert "📥 <i>Background command" in h
    assert "\nAll four boxes accept mail. Sent 4 letters, no errors.\n" in h   # the answer: plain


def test_a_wrapped_call_is_one_block():
    h = tg_format.html("Bash(python3 - <<'EOF'\np=1…)\n⎿ \xa0ok")
    assert h.count("🔧") == 1 and "<code>Bash(python3 - &lt;&lt;'EOF'\np=1…)</code>" in h


def test_an_answer_with_html_and_broken_markup_is_text_not_tags():
    nasty = "if a < b && c > d: <b>bold <i>never closed\n**half** `tick _under"
    h = tg_format.html(nasty)
    assert "<b>bold" not in h and "&lt;b&gt;bold" in h
    assert visible(h) == nasty
    # every tag the formatter opens, it closes
    opened = re.findall(r"<(\w+)[^>/]*>", h)
    closed = re.findall(r"</(\w+)>", h)
    assert sorted(opened) == sorted(closed)


def test_nothing_is_lost_or_added_but_the_marks():
    v = visible(tg_format.html(SCREEN))
    assert v.replace("🔧 ", "").replace("📥 ", "").replace("⎿ \xa0", "") == \
        SCREEN.replace("⎿ \xa0", "")


def test_parts_fit_telegram_and_keep_every_line():
    long = "\n".join(f"line {i} " + "x" * 80 for i in range(400))
    text = "Bash(make)\n⎿ \xa0" + long + "\n\nDone."
    ps = tg_format.parts(text, 3900)
    assert len(ps) > 1
    for plain, h in ps:
        assert len(visible(h)) <= 4096
        assert sorted(re.findall(r"<(\w+)[^>/]*>", h)) == sorted(re.findall(r"</(\w+)>", h))
    assert "".join(p for p, _ in ps).count("line ") == 400
    assert ps[-1][1].rstrip().endswith("Done.")


def test_fit_keeps_the_tail_under_the_limit():
    text = "Bash(x)\n" + "\n".join("y" * 50 for _ in range(200))
    h = tg_format.fit(text, 4096)
    assert len(visible(h)) <= 4096 and visible(h).rstrip().endswith("y" * 50)


def test_on_reads_the_list_each_time(tmp_path, monkeypatch):
    f = tmp_path / "on.json"
    monkeypatch.setattr(tg_format, "ON_FILE", str(f))
    assert tg_format.on("aaaa1111")                     # no file: on by default
    f.write_text(json.dumps(["aaaa1111"]))
    assert tg_format.on("aaaa1111") and not tg_format.on("bbbb2222")
    f.write_text("[]")
    assert not tg_format.on("aaaa1111")
    f.write_text(json.dumps(["*"]))
    assert tg_format.on("bbbb2222")                     # everyone
    for bad in ["{", '{"a": 1}', "[1, 2]"]:
        f.write_text(bad)
        assert not tg_format.on("aaaa1111"), bad
