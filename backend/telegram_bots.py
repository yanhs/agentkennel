"""The questions bot and the notifications bot (tg_bots.py) from the Telegram page: checked,
saved, tested, removed. A bot is saved only after it has written to the person once.

Part of status_server (the facade re-exports every name here)."""
import tg_bots
from backend import telegram as tg     # its names are filled in by the time anything is called

TG_TESTS = {
    "main": "✅ Your main bot works. Send /use to pick a terminal.",
    "questions": ("❓ AgentKennel's questions will come here, with buttons: what your agents ask you, "
                  "and whether to let a new guest in."),
    "notify": ("🔔 AgentKennel's notifications will come here: guests' spending, strange requests, "
               "published sites, updates. Nothing here needs an answer."),
}


def tg_main(cfg):
    """(token, owner id) of the main bot: the bridge's own settings when systemd runs it."""
    if tg.tg_systemd_active():
        import tg_tell
        token, owner, _ = tg_tell.settings()
        if token and owner:
            return token, str(owner)
    return cfg.get("token") or "", str(cfg.get("owner") or "")


def tg_refusal(role, token, cfg, main_token="", any_shape=False):
    """Why this token can't be this bot, before Telegram is asked; "" = go on."""
    if not any_shape and not tg_bots.TOKEN_RE.fullmatch(token):
        return "That doesn't look like a bot token (123456:ABC-DEF…, from @BotFather)."
    return tg_bots.clash(role, token, cfg, main_token)


def tg_set_bot(role, token):
    cfg = tg.tg_load()
    token = (token or "").strip()
    name = tg_bots.NAMES[role]
    main, owner = tg_main(cfg)
    if not (main and owner):
        return tg_bots.Refused(f"Set up your main bot first: the {name} writes to the same Telegram id.")
    if not token:
        return tg_bots.Refused(f"Paste the token of your {name} first.")
    why = tg_refusal(role, token, cfg, main)
    if why:
        return tg_bots.Refused(why)
    ok, why = tg.tg_send(token, owner, TG_TESTS[role])
    if not ok:
        return tg_bots.Refused("Not saved. " + tg.tg_explain(why))
    # the owner goes with it: under systemd this file may not have the main bot at all
    tg.tg_save({**cfg, "owner": cfg.get("owner") or owner, tg_bots.KEYS[role]: token})
    tg_bots.answered(role, True)
    if role == "questions" and not (tg.tg_systemd_active() or tg.tg_running()):
        return "Saved, and it has written to you. Its buttons work once the main bot is started."
    return f"Saved: your {name} has just written to you."


def tg_remove_bot(role):
    cfg = tg.tg_load()
    cfg.pop(tg_bots.KEYS[role], None)
    tg.tg_save(cfg)
    tg_bots.answered(role, True)
    return f"Removed. {'Questions' if role == 'questions' else 'Notifications'} come to your main bot again."


def tg_test_bot(role):
    cfg = tg.tg_load()
    main, owner = tg_main(cfg)
    token = main if role == "main" else cfg.get(tg_bots.KEYS[role]) or ""
    if not (token and owner):
        return tg_bots.Refused(f"There is no {tg_bots.NAMES[role]} yet: save it first.")
    base = tg.tg_api_base() if role == "main" else ""
    ok, why = tg.tg_send(token, owner, TG_TESTS[role], *([base] if base else []))
    if role != "main":
        tg_bots.answered(role, ok)
    return "Sent: look in Telegram." if ok else tg_bots.Refused(tg.tg_explain(why))


# the names of when there was only the notifications bot; status_server keeps every name it had
TG_NOTIFY_TEST, TG_TOKEN_RE = TG_TESTS["notify"], tg_bots.TOKEN_RE


def tg_notify_action(notify_token):
    return tg_set_bot("notify", notify_token) if (notify_token or "").strip() else tg_remove_bot("notify")
