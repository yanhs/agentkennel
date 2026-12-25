#!/usr/bin/env python3
"""Send the owner a Telegram message from this terminal; his reply comes back here.

    tg_tell.py "<text>"            from inside a terminal of the dashboard
    tg_tell.py --from <id> "<text>"   from cron or a script: name the terminal
    tg_tell.py --notify "<text>"   no reply needed: to the notifications bot, if there is one
    echo "<text>" | tg_tell.py -   the text from stdin

The bridge's own bot (@<your bridge bot>) sends it, signed at the end with the terminal's
name from the dashboard. When the owner replies to the message in Telegram, the bridge types
the reply into this terminal — whichever terminal is picked with /use — and loads it
first if it was unloaded. Exit 0 only when Telegram answered ok for every part;
1 = Telegram refused or could not be reached; 2 = no terminal, no text or no settings.

With TG_NOTICES_TO=<terminal id> set, a terminal that is not the one picked in Telegram does
not write there: its message is typed into that lead terminal instead (tg_lead.py).

--notify: no reply is needed. The message goes to the notifications bot when one is set on the
dashboard's Telegram page (a reply there reaches nobody), else as any other.

Settings: TG_BRIDGE_TOKEN and TG_BRIDGE_OWNER from the environment, else from the .env
next to this file (the bridge's own), else from the dashboard's Telegram page
(.sessions/telegram.json); TG_BRIDGE_API_BASE as the bridge uses it.
The token is never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import library        # noqa: E402
import library_cli    # noqa: E402
import talk_log       # noqa: E402
import tg_bots        # noqa: E402
import tg_lead        # noqa: E402
import tg_notices     # noqa: E402
import tg_pins        # noqa: E402
import tg_questions   # noqa: E402
import tg_sign        # noqa: E402

PART = 3900           # Telegram allows 4096 per message
TIMEOUT = 20


def _env_file(path: str) -> dict:
    out = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                out[k.strip().removeprefix("export ").strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def setting(key: str, env=None, env_path=None) -> str:
    env = os.environ if env is None else env
    return env.get(key) or _env_file(env_path or os.path.join(HERE, ".env")).get(key, "")


def settings(env=None, env_path=None) -> tuple[str, str, str]:
    get = lambda k: setting(k, env, env_path)    # noqa: E731
    token, owner = get("TG_BRIDGE_TOKEN"), get("TG_BRIDGE_OWNER")
    if not (token and owner):                    # set up on the dashboard's page instead
        cfg = tg_bots.load()
        token, owner = str(cfg.get("token") or ""), str(cfg.get("owner") or "")
    return token, owner, get("TG_BRIDGE_API_BASE").rstrip("/")


def who(aid: str, lib_file: str | None = None) -> tuple[str, str] | None:
    """(name, id) as the dashboard has them; None for a terminal that is not there."""
    if aid.isdigit():
        return "", aid
    try:
        lib = library.load(lib_file or library.LIB_FILE)
    except (OSError, ValueError, library.CorruptRegistry):
        return None
    e = library.find_or_alias(lib, aid)
    if e is None or library.is_trashed(e):
        return None
    name = " ".join(str(e.get("name", "")).split())[:60]
    return name, e["id"]


def label_of(aid: str, lib_file: str | None = None) -> str | None:
    """«name» · id; #n for an old slot number; None for a terminal that is not there."""
    w = who(aid, lib_file)
    if w is None:
        return None
    return f"#{aid}" if aid.isdigit() else f"«{w[0]}» · {w[1]}"


def parts(text: str, size: int = PART) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)] or [""]


def send(token: str, chat: str, text: str, api_base: str = "", markup: dict | None = None) -> int | None:
    """Telegram's message id, or None when it did not answer ok."""
    url = f"{api_base or 'https://api.telegram.org'}/bot{token}/sendMessage"
    msg = {"chat_id": chat, "text": text, "disable_web_page_preview": True}
    if markup:
        msg["reply_markup"] = markup
    body = json.dumps(msg).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            ans = json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as ex:
        print(f"tg_tell: Telegram did not answer: {type(ex).__name__}", file=sys.stderr)
        return None
    if not ans.get("ok"):
        print(f"tg_tell: Telegram refused: {str(ans.get('description', ''))[:200]}", file=sys.stderr)
        return None
    return (ans.get("result") or {}).get("message_id")


def _is_manager(aid: str, lib_file: str | None = None) -> bool:
    """Is this the terminal the person talks to on the Chat page (talk.json)?"""
    try:
        with open(os.path.join(talk_log.folder(lib_file), "talk.json")) as f:
            chosen = library.find_or_alias(library.load(lib_file or library.LIB_FILE), json.load(f)["manager"])
    except (OSError, ValueError, KeyError, TypeError, library.CorruptRegistry):
        return False
    me = who(aid, lib_file)
    return bool(chosen and me) and chosen["id"] == me[1]


def tell(aid: str, text: str, qid: str | None = None, sender=None, store=None,
         lib_file=None, registry=None, buttons: dict | None = None,
         lead_text: str = "", deliver=None, notify: bool = False) -> tuple[int, str]:
    """Send `text` to the owner as terminal `aid`'s notice and record the route (and the
    board question `qid` it carries, if any). (exit code, what to print): 0 sent; 1 Telegram
    refused or could not be reached; 2 no terminal, no text or no settings. A message that
    goes to the lead terminal instead (tg_lead) is typed there as `lead_text`, else `text`.
    A question goes to the questions bot, `notify` (no reply needed) to the notifications bot,
    when the person has one (tg_bots)."""
    sender = sender or send
    text = text.strip()
    if not text:
        return 2, "tg_tell: nothing to send"
    label = label_of(aid, lib_file)
    if label is None:
        return 2, f"tg_tell: no terminal {aid} on the dashboard"
    token, owner, api_base = settings()
    def keep() -> bool:                          # in words, for the panel's Chat page
        return not qid and talk_log.add(who(aid, lib_file)[1], text, "notify" if notify else "tell", lib_file)
    if not token or not owner:
        if _is_manager(aid, lib_file) and keep():
            return 0, f"shown to the person in the panel's Chat as {label} (Telegram is not set up)"
        return 2, "tg_tell: TG_BRIDGE_TOKEN / TG_BRIDGE_OWNER are not set"
    note_token = tg_bots.extra("notify", token) if notify and not qid else ""
    # a terminal with a bot of its own (tg_pins) speaks through it, the text alone: that bot
    # has one terminal, so who it is and "reply to answer" say nothing. When that bot does not
    # answer, the rest goes through the bridge's bot, marked and signed, so nothing is lost
    pin_token = "" if note_token else tg_pins.token(aid, registry)
    lead = "" if pin_token or note_token else tg_lead.lead_for(aid, owner, setting("TG_NOTICES_TO"), lib_file)
    if lead:
        code, msg = tg_lead.pass_on(lead, label, lead_text or text, qid,
                                    setting("TG_NOTICES_FALLBACK_CMD"), deliver)
        return code, "tg_tell: " + msg
    keep()
    sign = tg_sign.line(*who(aid, lib_file))
    # (cut shorter than Telegram takes: every part in the bridge's bot is signed)
    chunks = parts(text, PART - 300)
    # the bot tried first; the main one takes over the rest when it does not answer
    ask_token = tg_bots.extra("questions", token) if qid and not pin_token else ""
    own, whose, key = ((pin_token, "the terminal's own bot", tg_pins.bot_name(aid)) if pin_token else
                       (ask_token, "the questions bot", tg_questions.NAME) if ask_token else
                       (note_token, "the notifications bot", ""))
    own_ids, ids, via = [], [], ""

    def say(tok, part, base, last):
        # buttons (a question's answers, tg_ask_buttons) go under the last part only
        return sender(tok, owner, part, base, markup=buttons) if buttons and last else \
            sender(tok, owner, part, base)
    for n, part in enumerate(chunks):
        mid, last = None, n == len(chunks) - 1
        if own and not via:
            mid = say(own, part if pin_token else tg_notices.notice_text(sign, part), "", last)
            role = "questions" if ask_token else "notify"
            if not pin_token:
                tg_bots.answered(role, mid is not None)
            tg_bots.sent("the terminal's own bot" if pin_token else role, f"terminal {aid}", mid is not None)
            if mid is not None:
                own_ids.append(mid)
                continue
            via = f"{whose} did not answer, so the main bot"
        part = tg_notices.notice_text(sign, part)
        if own:
            part = f"⚠️ ({via})\n" + part
        mid = say(token, part, api_base, last)
        tg_bots.sent("main", f"terminal {aid}", mid is not None)
        if mid is None:
            break
        ids.append(mid)
    if own_ids and key:                          # nobody reads replies in the notifications bot
        tg_notices.record(owner, own_ids, aid, path=store, qid=qid, bot=key)
    if ids:      # what did arrive can be answered
        tg_notices.record(owner, ids, aid, path=store, qid=qid)
    if len(own_ids) + len(ids) != len(chunks):
        return 1, "tg_tell: Telegram did not take the whole message"
    last = (ids or own_ids)[-1]
    how = f" ({via})" if via else (" through its own bot" if pin_token else f" through {whose}" if own else "")
    return 0, f"sent to Telegram as {label}{how} (message {last})"


def main(argv=None, sender=send, store=None, lib_file=None) -> int:
    ap = argparse.ArgumentParser(description="Message the owner from this terminal; "
                                             "his Telegram reply comes back here.")
    ap.add_argument("--from", dest="aid", default="", help="terminal id (outside a terminal)")
    ap.add_argument("--notify", action="store_true",
                    help="no reply needed: to the notifications bot, if there is one")
    ap.add_argument("text", help='the message, or "-" for stdin')
    a = ap.parse_args(argv)
    text = sys.stdin.read() if a.text == "-" else a.text
    if not text.strip():
        print("tg_tell: nothing to send", file=sys.stderr)
        return 2
    aid = (a.aid or library_cli.pane_session()).strip()
    if not tg_notices.valid_aid(aid):
        print("tg_tell: run it inside a terminal of the dashboard, or give --from <terminal id>",
              file=sys.stderr)
        return 2
    code, msg = tell(aid, text, sender=sender, store=store, lib_file=lib_file, notify=a.notify)
    print(msg, file=sys.stdout if code == 0 else sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
