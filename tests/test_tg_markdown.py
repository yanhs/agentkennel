"""Claude's markdown in Telegram (owner 23.12.2026): the answer's own bold, lists, code; a table
preformatted; half-written markup shown as it is; nothing lost when the screen is too short."""
import html as _html
import random
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tg_format  # noqa: E402

ALLOWED = {"b", "i", "s", "a", "code", "pre", "blockquote"}


class Strict(HTMLParser):
    """Refuses what Telegram refuses: unknown tags, tags closed out of order or left open."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.text = [], ""

    def handle_starttag(self, tag, attrs):
        assert tag in ALLOWED, tag
        self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open and self.open.pop() == tag, tag

    def handle_data(self, data):
        self.text += data


def shown(h):
    p = Strict()
    p.feed(h)
    p.close()
    assert not p.open, (p.open, h)
    assert not re.search(r"&(?!amp;|lt;|gt;|quot;)", h), h
    return p.text


def look(text):
    return "\n".join(m for _, m in tg_format.answer(text))


@pytest.mark.parametrize("src, want", [
    ("**Done:** it works", "<b>Done:</b> it works"),
    ("run `a < b && c` now", "run <code>a &lt; b &amp;&amp; c</code> now"),
    ("- one\n  - two\n1. three", "• one\n  • two\n1. three"),
    ("## Result **now**", "<b>Result now</b>"),
    ("an *important* and _quiet_ word, ~~gone~~",
     "an <i>important</i> and <i>quiet</i> word, <s>gone</s>"),
    ("**bold with `code` in it**", "<b>bold with <code>code</code> in it</b>"),
    ("[site](https://a.example/x?a=1&b=2)", '<a href="https://a.example/x?a=1&amp;b=2">site</a>'),
    ("see [app.py](src/app.py:4)", "see app.py (src/app.py:4)"),
    ("> said\n> so", "<blockquote>said\nso</blockquote>"),
    ("```python\nif a < b:\n    **x**\n```\nafter", "<pre>if a &lt; b:\n    **x**</pre>\n\nafter"),
])
def test_the_marks_become_the_look(src, want):
    assert look(src) == want
    shown(look(src))


@pytest.mark.parametrize("src", [
    "**half", "a `half", "2 * 3 * 4", "my_var_name and other_var", "*.py and *.js", "[a](b",
    "** x **", "5 < 6 & 7 > 2 </b>", "<script>alert(1)</script>", "&lt; stays",
])
def test_what_is_not_markup_stays_as_written(src):
    assert shown(look(src)) == src


def test_a_code_block_still_being_written_is_code_to_the_end():
    assert look("Here:\n```\nx = 1\n**y") == "Here:\n<pre>x = 1\n**y</pre>"


def test_a_table_is_preformatted_and_lined_up():
    h = look("| Name | N |\n|---|---:|\n| **long name** | 5 |\n| `x` | 12 |\n\nafter")
    body = re.search(r"<pre>(.*)</pre>", h, re.S)[1].split("\n")
    assert [row.index("│") for row in (body[0], body[2], body[3])] == [10, 10, 10]
    assert "**" not in h and "`" not in h and h.endswith("after")


def test_any_text_gives_markup_telegram_takes():
    rnd = random.Random(7)
    bits = ["**", "*", "_", "__", "`", "```", "\n", " ", "a", "Bc", "<", ">", "&", "[x](",
            "http://a.b/c)", "|", "---|---", "\\", "~~", "- ", "# ", "> ", "\n\n"]
    for _ in range(3000):
        text = "".join(rnd.choice(bits) for _ in range(rnd.randint(1, 25)))
        for _, m in tg_format.answer(text):
            shown(m)


def test_a_long_answer_is_split_and_nothing_is_lost():
    block = "\n".join(f"line {i} of <code>" for i in range(400))
    text = f"**Start**\n```\n{block}\n```\n" + "word " * 2000 + "**end**"
    msgs = tg_format.answer(text)
    assert len(msgs) > 3
    got = ""
    for plain, m in msgs:
        t = shown(m)
        assert len(t) <= 4000 and t == plain
        got += t + " "
    assert re.findall(r"\w+", got) == re.findall(r"\w+", text)


# ── on the screen ───────────────────────────────────────────────────────────

ANSWER = ("**Result.** The deploy went through and the service answers on every address we tried "
          "today.\n\n- first `item`\n- second item\n\n| A | B |\n|---|---|\n| one | two |\n\n"
          "That is all there was to say about it.")
SCREEN = ("Bash(ls)\n⎿ \xa0file.txt\n\nResult. The deploy went through and the service answers\n"
          "on every address we tried today.\n\n- first item\n- second item\n\n│ A   │ B   │\n"
          "│ one │ two │\n\nThat is all there was to say about it.\n\n✻ Cogitated for 4s")


def _screen(text, texts):
    return "\n".join(m for _, m in tg_format.parts(text, texts=texts))


def test_the_answer_on_the_screen_gets_its_look_and_the_rest_stays():
    h = _screen(SCREEN, [ANSWER])
    assert h.startswith("🔧 <code>Bash(ls)</code>\n<blockquote>file.txt</blockquote>\n\n"
                        "<b>Result.</b> The deploy")
    assert "• first <code>item</code>" in h and "<pre>A" in h
    assert h.endswith("about it.\n\n<i>✻ Cogitated for 4s</i>")
    assert h.count("Result.") == 1 and h.count("second item") == 1 and h.count("one") == 1


def test_an_answer_taller_than_the_screen_comes_whole():
    # Claude Code draws on the alternate screen: what scrolled off is in no history
    points = [f"- point number {i} of the plan" for i in range(120)]
    text = "**Top of it**, never seen on the screen.\n\n" + "\n".join(points)
    h = _screen("\n".join(points[70:]) + "\n\n✻ Cogitated for 4s", [text])
    assert "<b>Top of it</b>" in h
    assert h.count("point number 70 ") == 1 and h.count("point number 3 ") == 1
    assert h.endswith("<i>✻ Cogitated for 4s</i>")


def test_an_answer_that_ends_with_a_wrapped_table():
    first = "Here is the comparison you asked me to make this morning:"
    text = first + "\n\n| A | B |\n|---|---|\n| one two three | four five six |"
    h = _screen(first + "\n\n│ A │ B │\n│ one two │ four five │\n│ three │ six │\n\n"
                "✻ Cogitated for 4s", [text])
    assert h.count("three") == 1 and "one two three │ four five six" in h and h.endswith("4s</i>")


def test_a_text_that_is_not_on_the_screen_changes_nothing():
    for texts in ([], ["Something else entirely that Claude wrote an hour ago."], ["Res"], [""]):
        assert _screen(SCREEN, texts) == _screen(SCREEN, None)


def test_a_half_written_answer_keeps_the_screens_words():
    half = "Bash(ls)\n⎿ \xa0file.txt\n\nResult. The deploy went thr"
    assert _html.unescape(_screen(half, [])).endswith("Result. The deploy went thr")


def test_short_answers_match_whole_lines_only():
    assert _screen("Yes, all of it\n\nYes", ["**Yes**"]) == "Yes, all of it\n\n<b>Yes</b>"
