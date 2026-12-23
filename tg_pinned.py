#!/usr/bin/env python3
"""A Telegram bot of one terminal: everything the owner writes to it goes to that terminal.

    tg_pinned.py <terminal id>        (systemd: claude-tg-pinned@<terminal id>.service)

The bot's token comes from tg_pins (the registry .sessions/tg_pinned.json names the env
file and variable; the token is never printed). The owner's text, voice note (transcribed
as in the bridge) or file is typed into the terminal — no /use, no Reply; an unloaded
terminal is loaded first, a busy one gets it as its next input, nothing is interrupted.
Delivered: a 👍 on his message. Not delivered (a shell in the pane, a question menu open,
the terminal could not load): the bot says why at once, keeps the message and tries again
every minute — and a Retry button. Nobody else is answered.

To the owner's message the terminal answers here once, when the turn ends: Claude's text as
one plain message (owner 21.12.2026: "two messages without an answer", then "only questions to
me come here; the terminal is in the other bot"). No live window, no tool lines; a button tap
gets only its ✅. The terminal's own messages come with tg_tell.py; its screen stays in the
bridge, which does not repeat turns typed through this bot (tg_pins.note_typed).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import uuid as _uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tg_ask_buttons  # noqa: E402
import tg_pins  # noqa: E402

RETRY_EVERY = 60
KEEP_PENDING = 24 * 3600
log = logging.getLogger("tg_pinned")


def pending_path(aid: str) -> str:
    return os.path.join(HERE, ".sessions", f"tg_pinned-{aid}-pending.json")


def load_pending(aid: str) -> list:
    try:
        with open(pending_path(aid)) as f:
            xs = json.load(f)
        return [x for x in xs if isinstance(x, dict) and isinstance(x.get("text"), str)]
    except (OSError, ValueError, TypeError):
        return []


def save_pending(aid: str, xs: list) -> None:
    p = pending_path(aid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(xs, f, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


class Pinned:
    """The bot's behaviour, separate from Telegram's transport (the tests drive it)."""

    def __init__(self, aid: str, owner_id: int, tb):
        self.aid, self.owner, self.tb = aid, int(owner_id), tb
        self.bot = tg_pins.bot_name(aid)
        self._tasks: set = set()                 # answers streaming into this bot
        self._sent = None                        # (session, id, transcript) of the last typing
        self.app_bot = None                      # the running bot

    def label(self) -> str:
        return self.tb.target_label(self.aid)

    async def deliver(self, text: str) -> tuple[bool, str]:
        """Type `text` into the terminal: (True, "") or (False, why not)."""
        tb = self.tb
        session, note, _code = await tb._load_topic(self.aid)
        if session is None:
            return False, f"the terminal could not be loaded: {note}"
        if not await tb._wait_ready(session):
            return False, f"Claude did not come up in the terminal in {tb.READY_TIMEOUT} s"
        sid = tb.library.id_from_tmux(session) or self.aid
        path = await asyncio.to_thread(tb.transcript_path, sid)
        async with tb.lock_for(session):
            if not await asyncio.to_thread(tb.pane_is_claude, sid, session):
                return False, "the terminal runs a shell, not Claude"
            if tb.parse_menu(await asyncio.to_thread(tb.visible, session)):
                return False, "a question menu is open in the terminal (Enter would pick an option)"
            tg_pins.note_typed(self.aid, text)    # the bridge does not repeat this turn
            await asyncio.to_thread(tb.send_text, session, text)
        tb._convo("IN", text, f"pinned bot {self.label()}")
        self._sent = (session, sid, path)
        return True, ""

    def final_answer(self, say, text: str) -> None:
        """When the turn his message started ends, its answer — Claude's text, in the look
        it wrote it in — as one message (owner 21.12: "only questions to me come here; the terminal is in the other
        bot"): no live window, no tool lines. say: coroutine(text)."""
        path = self._sent[2] if self._sent else None

        async def wait():
            give_up = time.monotonic() + FINAL_WAIT
            while time.monotonic() < give_up:
                done, final = await asyncio.to_thread(final_of, path, text)
                if done:
                    if final and self.tb.tg_format.on(self.aid):   # as Claude wrote it
                        for plain, markup in self.tb.tg_format.answer(final):
                            await self.tb._send_view(say, plain, markup)
                            self.tb._convo("OUT", markup, f"pinned bot {self.label()} html")
                        return
                    for part in self.tb.chunk(final) if final else []:
                        await say(part)
                    return
                await asyncio.sleep(FINAL_POLL)
        task = asyncio.get_running_loop().create_task(wait())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def typed_answer(self, aid: str, line: str, bot=None) -> tuple[bool, str]:
        """A board answer from a button tap: typed like his messages; nothing comes back here
        but the ✅ under the question. Another terminal's question: the board's own way."""
        if aid != self.aid:
            import tg_ask_buttons
            return await asyncio.to_thread(tg_ask_buttons._default_deliver, aid, line)
        return await self.deliver(line)

    def is_owner(self, msg) -> bool:
        user = getattr(msg, "from_user", None)
        return user is None or getattr(user, "id", None) == self.owner

    async def handle(self, msg, text: str) -> None:
        """One message from the owner, already as text."""
        if not text or not self.is_owner(msg):
            return
        ok, why = await self.deliver(text)
        if ok:
            await self._react(msg, "👍")
            self._mark_question(msg, text)
            self.final_answer(msg.reply_text, text)
            return
        item = {"id": _uuid.uuid4().hex[:8], "text": text, "t": int(time.time()),
                "q": self._question_of(msg)}
        save_pending(self.aid, load_pending(self.aid) + [item])
        await msg.reply_text(f"⚠️ Not delivered to {self.label()}: {why}.\n"
                             "Kept: I try again every minute, or tap Retry.",
                             reply_markup=self.retry_markup(item["id"]))

    async def retry(self, pid: str | None = None, say=None) -> int:
        """Try the kept messages again (all, or the one `pid`); → how many got through."""
        xs, keep, done = load_pending(self.aid), [], 0
        now = time.time()
        for x in xs:
            if pid is not None and x.get("id") != pid:
                keep.append(x)
                continue
            ok, why = await self.deliver(x["text"])
            if ok:
                done += 1
                if x.get("q"):
                    self._answer_question(x["q"], x["text"])
                if say:
                    await say(f"✅ Delivered now to {self.label()}: «{x['text'][:60]}»")
                    self.final_answer(say, x["text"])
            elif now - x.get("t", now) > KEEP_PENDING:
                if say:
                    await say(f"❌ Gave up after a day — not delivered to {self.label()} "
                              f"({why}). Your message:\n{x['text'][:3500]}")
            else:
                keep.append(x)
        save_pending(self.aid, keep)
        return done

    def retry_markup(self, pid: str):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        return InlineKeyboardMarkup([[InlineKeyboardButton("Retry", callback_data=f"pin:{pid}")]])

    # -- the board's questions (tracker.py ask --tg through this bot) ------------------
    def _question_of(self, msg):
        import tg_notices
        return tg_notices.reply_question(msg, self.owner, bot=self.bot)

    def _mark_question(self, msg, text: str) -> None:
        try:
            sys.path.insert(0, os.path.join(HERE, "tasks-dashboard"))
            import asks
            asks.answered_in_telegram(msg, text, self.owner, bot=self.bot)
        except Exception:      # the board's file must never break a delivery
            pass

    def _answer_question(self, qid: str, text: str) -> None:
        try:
            sys.path.insert(0, os.path.join(HERE, "tasks-dashboard"))
            import asks
            asks.mark_telegram(asks.STATE, qid, text)
        except Exception:
            pass

    @staticmethod
    async def _react(msg, emoji: str) -> None:
        try:
            await msg.set_reaction(emoji)
        except Exception:      # an old client or API: the reaction is a courtesy
            pass


# -- Telegram transport ------------------------------------------------------------

def build_app(p: Pinned, token: str):
    from telegram import Update
    from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                              MessageHandler, filters)
    tb = p.tb
    owner = filters.User(user_id=p.owner)

    async def on_start(update: Update, ctx):
        await update.message.reply_text(f"Everything you write here goes to {p.label()}: "
                                        "text, voice notes and files. Its own messages come here.")

    async def on_text(update: Update, ctx):
        await p.handle(update.message, tb._incoming_text(update.message))

    async def on_voice(update: Update, ctx):
        msg = update.message
        tmp = os.path.join("/tmp", f"tgpin_{_uuid.uuid4().hex}.oga")
        try:
            await (await msg.voice.get_file()).download_to_drive(tmp)
            text = await asyncio.to_thread(tb.transcribe_voice, tmp)
        except Exception as e:      # noqa: BLE001
            await msg.reply_text(f"⚠️ Could not transcribe: {str(e)[:200]}")
            return
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if not text:
            await msg.reply_text("🎙 Empty transcription (silence?).")
            return
        await msg.reply_text(f"🎙 \"{text}\"")
        await p.handle(msg, tb._mark_if_foreign(msg, text))

    async def on_file(update: Update, ctx):
        msg = update.message
        info = tb._media_info(msg)
        if not info:
            return
        media, kind, original, ext = info
        if (getattr(media, "file_size", 0) or 0) > tb.TG_DOWNLOAD_LIMIT:
            await msg.reply_text("⚠️ Telegram won't hand bots files larger than 20 MB.")
            return
        name = tb._stored_name(original, ext, _uuid.uuid4().hex[:8])
        dest = os.path.join(tb.TGFILES_DIR, name)
        try:
            os.makedirs(tb.TGFILES_DIR, exist_ok=True)
            await (await media.get_file()).download_to_drive(dest)
        except Exception as e:      # noqa: BLE001
            await msg.reply_text(f"⚠️ Could not save the file: {str(e)[:200]}")
            return
        url = tb._public_url(name)
        caption = tb._mark_if_foreign(msg, (getattr(msg, "caption", None) or "").strip())
        ref = f"📎 file: {dest}" + (f"\n{url}" if url != dest else "")
        await p.handle(msg, f"{caption}\n\n{ref}" if caption else ref)

    async def on_retry(update: Update, ctx):
        q = update.callback_query
        if getattr(update.effective_user, "id", None) != p.owner:
            await q.answer()
            return
        await q.answer("trying…")
        n = await p.retry((q.data or "").partition(":")[2], say=q.message.reply_text)
        if not n:
            await q.message.reply_text("⚠️ Still not delivered; kept, I keep trying every minute.")

    async def on_ask(update: Update, ctx):
        await tg_ask_buttons.on_tap(update.callback_query, p.owner, deliver=p.typed_answer)

    async def retry_loop(app):
        while True:
            await asyncio.sleep(RETRY_EVERY)
            if load_pending(p.aid):
                try:
                    await p.retry(say=lambda t: app.bot.send_message(p.owner, t))
                except Exception as e:      # noqa: BLE001 — the loop must live on
                    log.warning("retry failed: %s", type(e).__name__)

    async def post_init(app):
        p.app_bot = app.bot
        app.create_task(retry_loop(app))

    app = (Application.builder().token(token).post_init(post_init).concurrent_updates(True)
           .connect_timeout(10).read_timeout(15).write_timeout(15).build())
    app.add_handler(CommandHandler("start", on_start, filters=owner))
    app.add_handler(CallbackQueryHandler(on_retry, pattern=r"^pin:"))
    app.add_handler(CallbackQueryHandler(on_ask, pattern=tg_ask_buttons.PATTERN))
    # Claude's question menus in an answer streamed here: the bridge's handlers work on
    # whichever bot got the tap
    app.add_handler(CallbackQueryHandler(tb.on_menu_select_cb, pattern=r"^msel:"))
    app.add_handler(CallbackQueryHandler(tb.on_menu_chat_cb, pattern=r"^mchat:"))
    app.add_handler(MessageHandler(owner & filters.VOICE, on_voice))
    app.add_handler(MessageHandler(
        owner & (filters.Document.ALL | filters.PHOTO | filters.VIDEO | filters.AUDIO), on_file))
    app.add_handler(MessageHandler(owner & (filters.TEXT | filters.CAPTION) & ~filters.COMMAND, on_text))
    return app


FINAL_WAIT = 2 * 3600       # s: a turn longer than this gets no final here
FINAL_POLL = 3.0


def _norm(s: str) -> str:
    return " ".join((s or "").split())


def final_of(path: str | None, text: str) -> tuple[bool, str]:
    """(done, Claude's text) of the turn `text` opened: the latest main-thread turn opener
    typed by the owner with that text, and the replies after it until one ends the turn."""
    if not path:
        return False, ""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 8 * 1024 * 1024))
            lines = f.read().splitlines()
    except OSError:
        return False, ""
    want = _norm(text)[:200]
    start = None
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i]
        if b'"turnOrigin":"human"' not in line or b'"isSidechain":true' in line:
            continue
        try:
            c = (json.loads(line).get("message") or {}).get("content")
        except ValueError:
            continue
        if isinstance(c, list):
            c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
        if isinstance(c, str) and _norm(c)[:200] == want:
            start = i
            break
    if start is None:
        return False, ""
    import tg_bridge as tb
    texts, done = [], False
    for line in lines[start + 1:]:
        if b'"turnOrigin"' in line and b'"isSidechain":true' not in line:
            break                                  # the next turn
        r = tb._parse_record(line) if b'"assistant"' in line else None
        if r is None:
            continue
        if r["text"]:
            texts.append(r["text"])
        if r["stop"] in tb.TERMINAL_STOPS:
            done = True
    return done, "\n".join(texts).strip()


def streams_file(aid: str) -> str:
    return os.path.join(HERE, ".sessions", f"tg_pinned-{aid}-streams.json")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    aid = (argv or [""])[0]
    token = tg_pins.token(aid)
    if not token:
        print(f"tg_pinned: terminal {aid!r} has no bot of its own in {tg_pins.REGISTRY}",
              file=sys.stderr)
        return 2
    owner = int(os.environ.get("TG_BRIDGE_OWNER", "0") or 0)
    if not owner:
        print("tg_pinned: TG_BRIDGE_OWNER is not set", file=sys.stderr)
        return 2
    os.environ.setdefault("TG_BRIDGE_TOKEN", "0:unused")   # tg_bridge reads it on import
    import tg_bridge as tb
    tb.STREAMS_FILE = streams_file(aid)          # its running answers, apart from the bridge's
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)   # its request log carries the token
    build_app(Pinned(aid, owner, tb), token).run_polling(allowed_updates=["message", "callback_query"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
