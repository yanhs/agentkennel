"""tracker.py's commands for the board's "For you" section (asks.py):

  tracker.py ask "<text>" [--kind decision|errand] [--options "yes|no"] [--task <id>]
                          [--from <terminal id>] [--tg]
  tracker.py asks                       open and answered questions
  tracker.py ask-close <id> [--note "..."]   the asker withdraws its question

The asking terminal is --from when given (as in tg_tell.py), else the one this runs in
(library_cli.pane_session()). With neither the question is refused: its answer would
have nowhere to go. --tg also sends it to the owner in Telegram (tg_tell); his reply there is
typed into the asker by the bridge and marks the question answered.
"""
from __future__ import annotations

import sys
from pathlib import Path

import asks

COMMANDS = ("ask", "asks", "ask-close")


def add_parsers(sub) -> None:
    p = sub.add_parser("ask", help="ask the owner (the board's For you section)")
    p.add_argument("text")
    p.add_argument("--kind", default="decision", choices=asks.KINDS)
    p.add_argument("--options", default="", help='quick answers, "|" between: "yes|no"')
    p.add_argument("--task", default=None, help="the task this is about")
    p.add_argument("--from", dest="aid", default="", help="the asking terminal (default: the one this runs in)")
    p.add_argument("--tg", action="store_true", help="also send it to the owner in Telegram")
    sub.add_parser("asks", help="open and answered questions")
    p = sub.add_parser("ask-close", help="withdraw a question")
    p.add_argument("qid")
    p.add_argument("--note", default=None)


def _asker(a) -> str:
    import library_cli
    return (a.aid or library_cli.pane_session() or "").strip()


def _tg_text(q: dict) -> str:
    """The question; its options come as buttons under it (tg_ask_buttons)."""
    what = "Errand" if q["kind"] == "errand" else "Decision"
    more = "\nTap an answer, or reply with your own." if q["options"] else ""
    return f"❓ {what} {q['id']}: {q['text']}{more}"


def _lead_text(q: dict) -> str:
    """The same question for the lead terminal (tg_lead): no buttons there, so options in words."""
    options = f" Options: {' | '.join(q['options'])}." if q["options"] else ""
    return f"({q['kind']}) {q['text']}{options}"


def run(a, state: Path) -> int:
    if a.cmd == "ask":
        import library
        import tg_tell
        aid = _asker(a)
        if not aid:
            print("ask: run it inside a terminal of the dashboard, or give --from <terminal id>",
                  file=sys.stderr)
            return 2
        label = tg_tell.label_of(aid) if library.valid_id(aid) else None
        if label is None:
            print(f"ask: no terminal {aid!r} on the dashboard (--from takes an 8-character "
                  "terminal id)", file=sys.stderr)
            return 2
        try:
            q = asks.create(state, a.text, aid=aid, label=label, kind=a.kind,
                            options=a.options.split("|") if a.options else None, task=a.task)
        except ValueError as ex:
            print(f"ask: {ex}", file=sys.stderr)
            return 2
        print(q["id"])
        print(f"asked as {label}: the owner's answer will be typed into this terminal",
              file=sys.stderr)
        if a.tg:
            import tg_ask_buttons
            buttons = tg_ask_buttons.markup(q["id"], q["options"]) if q["options"] else None
            code, msg = tg_tell.tell(aid, _tg_text(q), qid=q["id"], buttons=buttons,
                                      lead_text=_lead_text(q))
            print(msg.replace("tg_tell:", "ask --tg:"), file=sys.stderr)
            if code:
                print("ask --tg: the question is on the board anyway", file=sys.stderr)
                return 1
        return 0

    if a.cmd == "asks":
        rows = [q for q in asks.all_asks(state) if q["status"] != "closed"]
        if not rows:
            print("no questions")
        for q in rows:
            line = f"{q['id']}  {q['status']:<11} {q['kind']:<8} {q['label']}  {q['created']}  {q['text']}"
            if q["answer"]:
                line += f"\n        answer ({q['via']}, {q['answered_at']}): {q['answer']}"
            if q["error"]:
                line += f"\n        not delivered: {q['error']}"
            print(line)
        return 0

    if a.cmd == "ask-close":
        try:
            asks.close(state, a.qid, a.note)
        except KeyError:
            print(f"ask-close: no question {a.qid}", file=sys.stderr)
            return 2
        except ValueError as ex:
            print(f"ask-close: {ex}", file=sys.stderr)
            return 1
        print(f"closed {a.qid}")
        return 0
    return 2
