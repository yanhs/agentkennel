"""Which of the person's bots a message goes to (tg_bots.py, tg_tell.py): a question to the
questions bot, what needs no reply to the notifications bot, all else, and anything a bot of
those two did not take, to the main one. With one bot everything goes there, as before."""
import json
import os

import pytest

from tests.test_board_asks_cli import A, env, run  # noqa: F401  (fixture)
import tg_bots           # noqa: E402  (on the path through the line above)
import tg_notices        # noqa: E402
import tg_pins           # noqa: E402
import tg_tell           # noqa: E402

MAIN, ASK, NOTE = "1:MAIN", "2:ASK", "3:NOTE"
OWNER = "4242"
BOTH = dict(token=MAIN, owner=OWNER, questions_token=ASK, notify_token=NOTE)


@pytest.fixture
def tg(env, tmp_path, monkeypatch):
    """.conf(...) = the Telegram page's settings; .sent = [(token, text, buttons)]; .down = dead bots;
    .tell(...) = tg_tell.py's command line."""
    path = str(tmp_path / "telegram.json")
    monkeypatch.setenv("AGENTKENNEL_TG_CONF", path)
    monkeypatch.setenv("TG_BRIDGE_TOKEN", MAIN)
    monkeypatch.setenv("TG_BRIDGE_OWNER", OWNER)
    monkeypatch.setattr(tg_pins, "REGISTRY", str(tmp_path / "pins.json"))

    class T:
        sent, down = [], set()

        def conf(self, **cfg):
            tg_bots.save(cfg, path)

        def tell(self, *argv):
            return tg_tell.main(["--from", A, *argv], sender=send)
    t = T()
    t.sent, t.down = [], set()

    def send(token, chat, text, base="", markup=None):
        if token in t.down:
            return None
        assert chat == OWNER
        t.sent.append((token, text, markup))
        return 100 + len(t.sent)
    monkeypatch.setattr(tg_tell, "send", send)
    return t


def ask(capsys, *more):
    return run(["ask", "Ship it?", "--from", A, "--tg", *more], capsys)


def test_a_question_goes_to_the_questions_bot_with_its_buttons(tg, capsys):
    tg.conf(**BOTH)
    code, out, _ = ask(capsys, "--options", "Yes|No")
    [(token, text, markup)] = tg.sent
    assert code == 0 and token == ASK and "Ship it?" in text and A in text
    assert [r[0]["text"] for r in markup["inline_keyboard"]] == ["Yes", "No"]
    qid = out.strip()
    assert tg_notices.question(OWNER, 101, bot="questions") == qid      # a reply there finds it
    assert tg_notices.question(OWNER, 101) is None                      # and not in the main chat


def test_an_agents_message_stays_in_the_main_bot(tg):
    """It can be answered, and the answer goes back to the agent: that is the main bot's chat."""
    tg.conf(**BOTH)
    assert tg.tell("done, look") == 0
    assert [t for t, _, _ in tg.sent] == [MAIN]
    assert tg_notices.author(OWNER, 101) == A


def test_a_message_that_needs_no_reply_goes_to_the_notifications_bot(tg):
    tg.conf(**BOTH)
    assert tg.tell("--notify", "backup finished") == 0
    [(token, text, _)] = tg.sent
    assert token == NOTE and "backup finished" in text and A in text


@pytest.mark.parametrize("cfg", [{}, dict(token=MAIN, owner=OWNER),
                                 dict(token=MAIN, owner=OWNER, notify_token=NOTE)])
def test_without_a_questions_bot_questions_go_to_the_main_one(tg, capsys, cfg):
    tg.conf(**cfg)
    assert ask(capsys, "--options", "Yes|No")[0] == 0
    [(token, _, markup)] = tg.sent
    assert token == MAIN and markup and tg_notices.question(OWNER, 101)


def test_without_a_notifications_bot_nothing_changes(tg):
    tg.conf(token=MAIN, owner=OWNER, questions_token=ASK)
    tg.tell("--notify", "backup finished")
    assert tg.sent[0][0] == MAIN and tg_notices.author(OWNER, 101) == A


def test_a_bot_that_does_not_answer_is_stood_in_for_by_the_main_one(tg, capsys):
    tg.conf(**BOTH)
    tg.down = {ASK, NOTE}
    assert ask(capsys, "--options", "Yes|No")[0] == 0
    assert tg.tell("--notify", "backup finished") == 0
    assert [t for t, _, _ in tg.sent] == [MAIN, MAIN]
    assert "questions bot did not answer" in tg.sent[0][1] and tg.sent[0][2]
    assert tg_notices.question(OWNER, 101)                              # answerable where it is


def test_a_terminal_with_a_bot_of_its_own_asks_there(tg, capsys, tmp_path):
    tg.conf(**BOTH)
    (tmp_path / "pin.env").write_text("PIN=8:PINNED\n")
    (tmp_path / "pins.json").write_text(json.dumps(
        {A: {"env_file": str(tmp_path / "pin.env"), "token_var": "PIN"}}))
    ask(capsys)
    tg.tell("--notify", "backup finished")
    assert [t for t, _, _ in tg.sent] == ["8:PINNED", NOTE]


def test_the_page_alone_is_enough_for_an_agent_to_write(tg, monkeypatch):
    """No .env: the main bot was set on the dashboard's page."""
    monkeypatch.delenv("TG_BRIDGE_TOKEN")
    monkeypatch.delenv("TG_BRIDGE_OWNER")
    monkeypatch.setattr(tg_tell, "_env_file", lambda path: {})
    tg.conf(token=MAIN, owner=int(OWNER))
    assert tg.tell("hello") == 0 and tg.sent[0][0] == MAIN


@pytest.mark.parametrize("bad", ["1:OTHER", NOTE, "8:x y", "", None, 5])
def test_a_questions_token_that_cannot_be_used_counts_as_none(bad):
    """Edited by hand, or the main bot was changed in .env later: two readers of one bot fight."""
    assert tg_bots.extra("questions", MAIN, {**BOTH, "questions_token": bad}) == ""


def test_a_page_shows_the_bots_number_only():
    assert tg_bots.mask("123:SECRET").startswith("123:") and "SECRET" not in tg_bots.mask("123:SECRET")
    assert "SECRET" not in tg_bots.mask("a-pass-SECRET") and tg_bots.mask("") == ""


def test_the_settings_are_replaced_whole(tmp_path):
    path = str(tmp_path / "s" / "telegram.json")
    tg_bots.save(BOTH, path)
    tg_bots.save({"token": MAIN}, path)
    assert tg_bots.load(path) == {"token": MAIN} and os.listdir(tmp_path / "s") == ["telegram.json"]
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_the_page_says_when_a_bot_is_silent_until_it_answers(tg, monkeypatch):
    import status_server as ss
    from backend import telegram_page as page
    monkeypatch.setattr(ss, "TG_CONF", tg_bots.conf_path())
    tg.conf(**BOTH)
    says = "has not taken messages since"
    assert says not in ss.tg_render()
    tg.down.add(NOTE)
    assert tg.tell("--notify", "disk is fine") == 0
    assert tg.sent[-1][0] == MAIN and "disk is fine" in tg.sent[-1][1]
    html = page.tg_render()
    assert html.count(says) == 1 and html.index("Notifications bot") < html.index(says)
    assert "NOTE" not in html
    tg.down.clear()
    assert tg.tell("--notify", "again") == 0 and tg.sent[-1][0] == NOTE
    assert says not in page.tg_render()


def log_lines():
    try:
        with open(tg_bots.log_path()) as f:
            return [line.split(maxsplit=1)[1].strip() for line in f]
    except OSError:
        return []


def test_every_message_leaves_a_line_with_the_bot_and_the_sender_but_no_text(tg, capsys):
    tg.conf(**BOTH)
    tg.tell("--notify", "backup is done")
    ask(capsys)
    tg.tell("look at this")
    tg.down = {NOTE}
    tg.tell("--notify", "backup is done")
    assert log_lines() == [f"notifications bot | terminal {A} | sent", f"questions bot | terminal {A} | sent",
                           f"main bot | terminal {A} | sent", f"notifications bot | terminal {A} | NOT sent",
                           f"main bot | terminal {A} | sent"]
    with open(tg_bots.log_path()) as f:
        text = f.read()
    assert not any(x in text for x in ("backup", "look at", "Ship it", MAIN, ASK, NOTE))
    assert os.stat(tg_bots.log_path()).st_mode & 0o777 == 0o600


def test_the_log_of_messages_does_not_grow_for_ever(tg, monkeypatch):
    monkeypatch.setattr(tg_bots, "LOG_MAX", 2000)
    for n in range(200):
        tg_bots.sent("notify", f"guests {n}", True)
    assert os.path.getsize(tg_bots.log_path()) <= 2100 and "guests 199 |" in log_lines()[-1]


def test_a_log_that_cannot_be_written_does_not_stop_a_message(tg, monkeypatch):
    monkeypatch.setattr(tg_bots, "log_path", lambda: "/proc/no/such.log")
    assert tg.tell("look at this") == 0 and len(tg.sent) == 1
