"""The questions bot: what waits for the person's answer comes here, with its buttons.

It runs inside the bridge (tg_bridge._post_init), because whoever sends a button must also
receive its tap: a second poller, on a token of its own. The token is read from the dashboard's
settings (tg_bots) every few seconds, so setting, changing or removing the bot needs no restart,
under systemd either.

Here come: Claude's question menus and permission questions of the terminal the person follows,
the board's questions (`tracker.py ask --tg`, sent by tg_tell.py) and "Let them in?" about a new
guest. A tap or a reply in words answers; what the terminal then does is shown in the main bot.
Only the owner is answered. `send` returns None when this bot isn't set or did not take the
message: the caller then uses the main bot, as without this module."""
from __future__ import annotations

import asyncio
import logging
import time
from types import SimpleNamespace

import tg_ask_buttons
import tg_bots
import tg_notices

NAME = "questions"          # its messages in tg_notices (one chat id, several bots)
CHECK_EVERY = 5.0           # s between looks at the settings
TRY_AGAIN = 60.0            # s before a bot that did not start is tried again
STOP_WAIT = 5.0
API = "https://api.telegram.org"
HELLO = ("Questions that wait for your answer come here: tap a button, or reply to the question "
         "in your own words. To write to a terminal, use your main bot.")
HOW = ("Nothing was sent. Tap a button, or reply to the question you are answering (swipe it, "
       "then type). To write to a terminal, use your main bot.")
OTHER = "Another question is open now"
log = logging.getLogger("tgbridge")


def in_reply(text: str) -> str:
    """The menu's hint: here an answer in words has to be a reply."""
    return text.replace("✍️ …or just type your answer", "✍️ …or reply to this message in your own words")


def _same(now: str, shown: str | None) -> bool:
    """The question on the screen is the one in the message. (Telegram trims spaces.)"""
    return " ".join(in_reply(now).split())[:3000] in " ".join((shown or "").split())


class Questions:
    def __init__(self, tb, main_bot, build=None):
        self.tb, self.main, self._build = tb, main_bot, build or build_app
        self.app, self.token = None, ""
        self.home: dict = {}            # terminal -> the main bot's chat that follows it
        self._again, self._closed, self._last_error = 0.0, False, ""

    # -- running ---------------------------------------------------------------------
    async def sync(self) -> None:
        """Run the bot the settings name now, or none."""
        want = ""
        if self.tb.OWNER_ID and not self._closed:
            want = await asyncio.to_thread(tg_bots.extra, "questions", self.tb.TOKEN)
        if want == self.token and (self.app or not want or time.monotonic() < self._again):
            return
        await self._stop()
        self.token = want
        if not want:
            return
        app = None
        try:
            app = self._build(self, want)
            await app.initialize()
            await app.updater.start_polling(allowed_updates=["message", "callback_query"],
                                            error_callback=self._polling_error)
            await app.start()
        except Exception as ex:          # noqa: BLE001 — its text may carry the token
            log.warning("questions bot did not start: %s", type(ex).__name__)
            tg_bots.answered(NAME, False)
            self._again = time.monotonic() + TRY_AGAIN
            if app is not None:
                await self._end(app)
            return
        self.app = app
        log.info("questions bot is running")

    async def loop(self) -> None:
        while not self._closed:
            try:
                await self.sync()
            except Exception as ex:      # noqa: BLE001 — the main bot must go on
                log.warning("questions bot: %s", type(ex).__name__)
            await asyncio.sleep(CHECK_EVERY)

    async def close(self, *_) -> None:
        self._closed = True
        await self._stop()

    async def _stop(self) -> None:
        app, self.app = self.app, None
        if app is not None:
            await self._end(app)

    @staticmethod
    async def _end(app) -> None:
        for step in (app.updater.stop, app.stop, app.shutdown):
            try:
                await asyncio.wait_for(step(), STOP_WAIT)
            except Exception:            # noqa: BLE001 — not running, or slow: go on
                pass

    def _polling_error(self, ex) -> None:
        kind = type(ex).__name__
        if kind != self._last_error:     # said once, not at every attempt
            log.warning("questions bot polling: %s", kind)
        self._last_error = kind

    # -- sending ---------------------------------------------------------------------
    async def send(self, text: str, markup=None, aid: str = "", chat_id=None):
        """The sent message, or None: then the main bot has to send it. `aid`: the terminal
        whose open question this is; `chat_id`: the main bot's chat where it goes on."""
        if self.app is None:
            return None
        try:
            m = await self.app.bot.send_message(self.tb.OWNER_ID, text[:self.tb.TG_EDIT_LIMIT],
                                                reply_markup=markup)
        except Exception as ex:          # noqa: BLE001
            log.warning("questions bot did not send: %s", type(ex).__name__)
            tg_bots.answered(NAME, False)
            tg_bots.sent(NAME, "bridge", False)
            return None
        tg_bots.answered(NAME, True)
        tg_bots.sent(NAME, "bridge", True)
        if aid:
            if chat_id is not None:
                self.home[aid] = chat_id
            try:
                await asyncio.to_thread(tg_notices.record, self.tb.OWNER_ID, [m.message_id], aid, bot=NAME)
            except (OSError, ValueError) as ex:      # the buttons still work
                log.warning("questions bot: no reply route: %s", type(ex).__name__)
        return m

    async def ask_menu(self, aid: str, menu_text: str, markup, chat_id=None):
        """A question open in a terminal."""
        label = await asyncio.to_thread(self.tb.target_label, aid)
        return await self.send(f"❓ {label}\n{in_reply(menu_text)}", markup, aid, chat_id)

    def or_main(self):
        """A bot for a caller that only sends: this one first, else the main one."""
        async def send_message(chat_id, text, reply_markup=None, **k):
            return (await self.send(text, reply_markup)
                    or await self.main.send_message(chat_id, text, reply_markup=reply_markup, **k))
        return SimpleNamespace(send_message=send_message)

    # -- answers ---------------------------------------------------------------------
    async def on_menu(self, update, ctx) -> None:
        """A tap on a terminal's question: the bridge's own handler presses the keys; the
        terminal's reply goes to the main bot."""
        q = update.callback_query
        kind, aid = (q.data or "").split(":")[:2]
        now = await self.tb.screen_menu(aid)
        if now is None:
            await q.answer("This question is closed")
            await _try(q.edit_message_reply_markup, reply_markup=None)
            return
        if not _same(now[0], getattr(q.message, "text", None)):
            await q.answer(OTHER)        # an old "Yes" must not answer it
            await _try(q.edit_message_reply_markup, reply_markup=None)
            await self.ask_menu(aid, *now)
            return

        async def send_message(chat_id, text, **k):
            return await self.main.send_message(self.home.get(aid, chat_id), text, **k)
        handler = self.tb.on_menu_chat_cb if kind == "mchat" else self.tb.on_menu_select_cb
        # it streams the reply for as long as the turn lasts: not a task the app waits for
        task = asyncio.get_running_loop().create_task(
            handler(update, SimpleNamespace(bot=SimpleNamespace(send_message=send_message))))
        self.tb._background.add(task)
        task.add_done_callback(self.tb._background_done)

    async def on_message(self, update, ctx) -> None:
        msg, tb = update.message, self.tb
        text = (getattr(msg, "text", None) or "").strip()
        aid = await asyncio.to_thread(tg_notices.reply_target, msg, tb.OWNER_ID, bot=NAME)
        if not aid or not text:
            await msg.reply_text(HOW)
            return
        if await asyncio.to_thread(tg_notices.reply_question, msg, tb.OWNER_ID, bot=NAME):
            why = await self._answer_board(msg, aid)
        else:
            why = await self._answer_menu(msg, aid, tb._mark_if_foreign(msg, text))
        if why:
            await msg.reply_text(f"⚠️ Not sent: {why}")
            return
        await _try(msg.reply_to_message.edit_reply_markup, reply_markup=None)
        await _try(msg.set_reaction, "👍")

    async def _answer_board(self, msg, aid: str) -> str:
        """Typed into the asking terminal as the owner's words; "" or why not."""
        import tg_pinned
        ok, why = await tg_pinned.Pinned(aid, self.tb.OWNER_ID, self.tb).deliver(self.tb._incoming_text(msg))
        if not ok:
            return f"{why}. The question waits on the task board too."
        await asyncio.to_thread(self.tb.board_asks.answered_in_telegram, msg, msg.text,
                                self.tb.OWNER_ID, bot=NAME)
        return ""

    async def _answer_menu(self, msg, aid: str, text: str) -> str:
        """The answer to a question open on the terminal's screen, in words."""
        tb = self.tb
        now = await tb.screen_menu(aid)
        if now is None:
            return "this question is closed. To write to the terminal, use your main bot."
        if not _same(now[0], getattr(msg.reply_to_message, "text", None)):
            await self.ask_menu(aid, *now)
            return "another question is open there now."
        session = tb.session_for(aid)
        async with tb.lock_for(session):
            menu = tb.parse_menu(await asyncio.to_thread(tb.visible, session))
            if not menu or not await tb._answer_freeform(session, menu, text):
                return "this question takes only the answers on its buttons."
        return ""


async def _try(call, *a, **k) -> None:
    """Take the buttons off, or react: a courtesy that may fail."""
    try:
        await call(*a, **k)
    except Exception:                    # noqa: BLE001 — an old or changed message
        pass


def build_app(qs: Questions, token: str):
    from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                              MessageHandler, filters)
    tb = qs.tb
    owner = filters.User(user_id=tb.OWNER_ID)

    def owner_only(handler):
        async def run(update, ctx):
            if getattr(update.effective_user, "id", None) != tb.OWNER_ID:
                await update.callback_query.answer()
                return
            await handler(update, ctx)
        return run

    async def on_ask(update, ctx):
        await tg_ask_buttons.on_tap(update.callback_query, tb.OWNER_ID)

    async def on_start(update, ctx):
        await update.message.reply_text(HELLO)

    async def on_error(update, ctx):
        log.warning("questions bot: %s", type(ctx.error).__name__)

    # its own BotFather token, so Telegram itself: TG_BRIDGE_API_BASE is the main bot's relay
    app = (Application.builder().token(token).base_url(f"{API}/bot").concurrent_updates(True)
           .connect_timeout(10).read_timeout(15).write_timeout(15).build())
    app.add_handler(CommandHandler("start", on_start, filters=owner))
    app.add_handler(CallbackQueryHandler(owner_only(qs.on_menu), pattern=r"^(msel|mchat):"))
    app.add_handler(CallbackQueryHandler(owner_only(on_ask), pattern=tg_ask_buttons.PATTERN))
    app.add_handler(CallbackQueryHandler(owner_only(tb.on_invite_cb), pattern=r"^ginv:"))
    app.add_handler(MessageHandler(owner & filters.UpdateType.MESSAGE & ~filters.COMMAND, qs.on_message))
    app.add_error_handler(on_error)
    return app
