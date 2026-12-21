"""Questions from agents to the owner: the board's "For you" section (owner 21.12.2026).

The owner: "a separate section, and I answer right there in it"; "I'll be your legs in the
real world". An agent asks (`tracker.py ask`) a decision or an errand; the board shows it to
the owner above the tasks; his answer is typed into the asking terminal as one line
(asks_deliver.py) and the question moves to the answered history.

A question is its own record in asks.json next to the board's state.json (not a task step):
  id (q + 4-8 hex), text, kind (decision|errand), options, task, aid (the asking terminal),
  label («name» · id), created, status, answer, answered_at, via (board|telegram), error, note.
Status: open -> sending -> answered | undelivered (-> sending again on Retry); open -> closed
(the asker withdrew it). "sending" is decided and written under the lock BEFORE any key is
typed, so a double click or two tabs never type an answer twice; a "sending" that never
finished (the board stopped mid-typing) counts as undelivered after SENDING_STALE seconds.

Writes are locked (archive.locked on asks.json) and atomic (archive.write_json).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
for _p in (str(BASE), str(BASE.parent)):
    if _p not in sys.path:
        sys.path.append(_p)
import archive        # noqa: E402

STATE = Path(os.getenv("TRACKER_STATE", str(BASE / "state.json")))
KINDS = ("decision", "errand")
OPEN = ("open", "sending", "undelivered")      # still waiting for the owner (or for typing)
MAX_ANSWER = 1000
MAX_TEXT = 4000
MAX_OPTIONS, MAX_OPTION = 6, 60
HEAD_CHARS = 60
SENDING_STALE = 180
HISTORY = 30            # answered questions the page gets
KEEP_DAYS = 30          # answered / closed ones are dropped after this
_QID = re.compile(r"q[0-9a-f]{4,8}")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def path_of(state: Path) -> Path:
    return Path(state).with_name("asks.json")


def valid_qid(qid) -> bool:
    return isinstance(qid, str) and _QID.fullmatch(qid) is not None


def iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).isoformat(
        timespec="seconds")


def _secs(s) -> float | None:
    try:
        d = datetime.fromisoformat(s or "")
    except (TypeError, ValueError):
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def one_line(text, limit: int = MAX_ANSWER) -> str:
    """Control characters and line breaks become spaces; runs of spaces one; at most limit."""
    return " ".join(_CTRL.sub(" ", str(text or "")).split())[:limit]


def typed_line(q: dict, answer: str) -> str:
    """What the asking terminal receives: the question's id and its start, then the answer."""
    head = one_line(q.get("text"))
    if len(head) > HEAD_CHARS:
        head = head[:HEAD_CHARS - 1].rstrip() + "…"
    return f"Owner's answer to question {q['id']} «{head}»: {answer}"


# --- the file --------------------------------------------------------------------

def _load(p: Path) -> list:
    try:
        data = json.loads(p.read_text())
    except (FileNotFoundError, ValueError):
        return []
    xs = data.get("asks") if isinstance(data, dict) else None
    return [q for q in xs if isinstance(q, dict) and valid_qid(q.get("id"))] if isinstance(xs, list) else []


def _save(p: Path, xs: list, now: float) -> None:
    cut = now - KEEP_DAYS * 86400
    keep = [q for q in xs if q.get("status") in OPEN
            or (_secs(q.get("answered_at") or q.get("closed_at") or q.get("created")) or now) >= cut]
    archive.write_json(p, {"asks": keep})


def _norm(q: dict, now: float) -> dict:
    """A "sending" that never finished is undelivered (the board stopped while typing)."""
    if q.get("status") == "sending" and now - (_secs(q.get("sending_at")) or 0) > SENDING_STALE:
        q["status"] = "undelivered"
        q["error"] = "the delivery did not finish (the board stopped while typing?)"
    return q


def _find(xs: list, qid) -> dict | None:
    return next((q for q in xs if q["id"] == qid), None) if valid_qid(qid) else None


def get(state: Path, qid: str, now: float | None = None) -> dict | None:
    q = _find(_load(path_of(state)), qid)
    return _norm(q, time.time() if now is None else now) if q else None


def all_asks(state: Path, now: float | None = None) -> list:
    now = time.time() if now is None else now
    return [_norm(q, now) for q in _load(path_of(state))]


# --- changes -----------------------------------------------------------------------

def create(state: Path, text: str, aid: str, label: str, kind: str = "decision",
           options=None, task: str | None = None, now: float | None = None) -> dict:
    text = str(text or "").strip()[:MAX_TEXT]
    if not text:
        raise ValueError("the question has no text")
    if kind not in KINDS:
        raise ValueError(f"kind is one of {', '.join(KINDS)}, not {kind!r}")
    opts = [o for o in (one_line(x, MAX_OPTION) for x in (options or [])) if o][:MAX_OPTIONS]
    now = time.time() if now is None else now
    p = path_of(state)
    with archive.locked(p):
        xs = _load(p)
        used = {q["id"] for q in xs}
        qid = next(i for i in iter(lambda: "q" + secrets.token_hex(3)[:5], None) if i not in used)
        q = {"id": qid, "text": text, "kind": kind, "options": opts,
             "task": one_line(task, 120) or None, "aid": aid, "label": one_line(label, 200),
             "created": iso(now), "status": "open", "answer": "", "answered_at": None,
             "via": None, "error": "", "note": ""}
        xs.append(q)
        _save(p, xs, now)
    return dict(q)


def close(state: Path, qid: str, note: str | None = None, now: float | None = None) -> dict:
    """The asker withdraws its question. KeyError: no such; ValueError: already answered."""
    now = time.time() if now is None else now
    p = path_of(state)
    with archive.locked(p):
        xs = _load(p)
        q = _find(xs, qid)
        if q is None:
            raise KeyError(qid)
        _norm(q, now)
        if q["status"] not in ("open", "undelivered"):
            raise ValueError(f"question {qid} is {q['status']}")
        q.update(status="closed", closed_at=iso(now), note=one_line(note, 500))
        _save(p, xs, now)
    return dict(q)


def claim(state: Path, qid: str, answer: str, via: str = "board",
          now: float | None = None) -> tuple[int, dict]:
    """Decide, under the lock, that THIS answer is the one typed: (200, question now
    "sending"), or 404 no such question, 400 empty answer, 409 answered / closed / in flight."""
    now = time.time() if now is None else now
    answer = one_line(answer)
    p = path_of(state)
    with archive.locked(p):
        xs = _load(p)
        q = _find(xs, qid)
        if q is None:
            return 404, {"error": "no such question"}
        _norm(q, now)
        if q["status"] not in ("open", "undelivered"):
            return 409, {"error": f"already {q['status']}", **public(q)}
        if not answer:
            return 400, {"error": "the answer is empty"}
        q.update(status="sending", answer=answer, via=via, answered_at=iso(now),
                 sending_at=iso(now), error="")
        _save(p, xs, now)
    return 200, dict(q)


def finish(state: Path, qid: str, ok: bool, error: str = "", now: float | None = None) -> dict:
    now = time.time() if now is None else now
    p = path_of(state)
    with archive.locked(p):
        xs = _load(p)
        q = _find(xs, qid)
        if q is None:          # removed meanwhile (pruned): nothing to mark
            return {"id": qid, "status": "answered" if ok else "undelivered", "error": error}
        q["status"] = "answered" if ok else "undelivered"
        q["error"] = "" if ok else one_line(error, 300) or "not delivered"
        q.pop("sending_at", None)
        _save(p, xs, now)
    return dict(q)


def answer(state: Path, qid: str, raw, now: float | None = None) -> tuple[int, dict]:
    """The owner's answer from the board: claimed, typed into the asker, marked.
    (200, answered) / (502, undelivered with the reason) / the claim's refusal."""
    code, q = claim(state, qid, raw if isinstance(raw, str) else "", "board", now)
    if code != 200:
        return code, q
    import asks_deliver       # here: tracker.py imports this module on every call
    ok, err = asks_deliver.deliver(q["aid"], typed_line(q, q["answer"]))
    q = finish(state, qid, ok, err, now)
    return (200 if ok else 502), public(q)


def recover(state: Path, now: float | None = None) -> int:
    """At the board's start nothing is being typed: a "sending" left by a stop mid-typing is
    undelivered now (Retry shows at once, not after SENDING_STALE)."""
    now = time.time() if now is None else now
    p = path_of(state)
    with archive.locked(p):
        xs = _load(p)
        hung = [q for q in xs if q.get("status") == "sending"]
        for q in hung:
            q.update(status="undelivered", error="the board restarted while typing; not sure it arrived")
            q.pop("sending_at", None)
        if hung:
            _save(p, xs, now)
    return len(hung)


def mark_telegram(state: Path, qid: str, text: str, now: float | None = None) -> bool:
    """The owner answered in Telegram (the bridge already typed it into the asker)."""
    now = time.time() if now is None else now
    p = path_of(state)
    with archive.locked(p):
        xs = _load(p)
        q = _find(xs, qid)
        if q is None or _norm(q, now)["status"] not in ("open", "undelivered"):
            return False
        q.update(status="answered", answer=one_line(text), via="telegram",
                 answered_at=iso(now), error="")
        _save(p, xs, now)
    return True


def answered_in_telegram(msg, text: str, owner_id: int, state: Path | None = None,
                         bot: str = "") -> str | None:
    """For the bridge, after it typed the owner's reply to a notice into its terminal: when
    that notice was a question (`ask --tg`), the question is answered. Never raises."""
    try:
        import tg_notices
        qid = tg_notices.reply_question(msg, owner_id, bot=bot)
        own = getattr(msg, "text", None) or getattr(msg, "caption", None)   # his words, not the quote
        if qid and mark_telegram(state or STATE, qid, own if isinstance(own, str) and own.strip() else text):
            return qid
    except Exception:          # the board's file must never break a Telegram reply
        pass
    return None


# --- for the page -------------------------------------------------------------------

PUBLIC = ("id", "text", "kind", "options", "task", "aid", "label", "created", "status",
          "answer", "answered_at", "via", "error")


def public(q: dict) -> dict:
    return {k: q.get(k) for k in PUBLIC}


def for_page(state: Path, now: float | None = None) -> list:
    """Every question still waiting (oldest first), then the latest answered ones."""
    xs = all_asks(state, now)
    waiting = sorted((q for q in xs if q["status"] in OPEN), key=lambda q: q.get("created") or "")
    done = sorted((q for q in xs if q["status"] == "answered"),
                  key=lambda q: q.get("answered_at") or "", reverse=True)[:HISTORY]
    return [public(q) for q in waiting + done]


def stamp(state: Path) -> str:
    try:
        st = path_of(state).stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return "none"


def exists(state: Path) -> bool:
    return path_of(state).exists()
