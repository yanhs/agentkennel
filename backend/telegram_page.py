"""The /telegram page: three bots, one form each. No token ever goes back into the page.

Part of status_server (the facade re-exports every name here)."""
import time
from html import escape

import tg_bots
from backend import telegram as tg     # its names are filled in by the time anything is called
from backend import telegram_bots as bots
from backend.auth_pages import _AUTH_HEAD

TG_CSS = """<style>
html,body{height:auto}body{min-height:100vh;padding:24px 0}
.card{width:min(92vw,460px)}
section{border-top:1px solid #30363d;margin-top:24px;padding-top:20px}
h2{margin:0 0 4px;font-size:16px}h2 small{color:#8b949e;font-size:12px;font-weight:400}
.sub{margin:0 0 6px}.row{display:flex;gap:8px;margin-top:12px}
.row button{margin:0;flex:1 1 auto;padding:11px 8px;white-space:nowrap}.quiet{background:#30363d}.quiet:hover{background:#3d444d}
.ok,.err{text-align:left;overflow-wrap:anywhere}code{overflow-wrap:anywhere}
</style>"""
TG_ABOUT = {
    "questions": ("Questions bot", "What waits for your answer, with buttons: your agents' questions and "
                  "“Let them in?” about a new guest.",
                  "Not set: questions come to the main bot."),
    "notify": ("Notifications bot", "What you only need to know: guests' spending, strange requests, "
               "published sites, updates.",
               "Not set: notifications come to the main bot."),
}


def _button(action, label, quiet=True):
    return f'<button type="submit" name="action" value="{action}"{" class=quiet" if quiet else ""}>{label}</button>'


def _token_field(role, token):
    hint = f"{tg_bots.mask(token)} saved" if token else "123456:ABC-DEF…"
    more = "paste a new one to change it" if token else "from @BotFather"
    return (f'<label for="t-{role}">Bot token ({more})</label>'
            f'<input id="t-{role}" name="token" placeholder="{escape(hint)}" autocomplete="off" '
            'autocapitalize="off" spellcheck="false">')


def _section(role, cfg, note):
    title, about, unset = TG_ABOUT[role]
    token = cfg.get(tg_bots.KEYS[role]) or ""
    more = _button("test", "Send test") + _button("remove", "Remove") if token else ""
    state = "" if token else f'<p class="sub">{unset}</p>'
    since = tg_bots.silent_since(role) if token else 0
    if since:
        state = (f'<p class="err">This bot has not taken messages since {time.strftime("%d %b, %H:%M", time.localtime(since))}; '
                 'they come to your main bot. Press Send test to see why, or paste its token again.</p>')
    return (f'<section><form method="POST" action="/telegram"><input type="hidden" name="bot" value="{role}">'
            f'<h2>{title} <small>optional</small></h2><p class="sub">{about}</p>{state}{_token_field(role, token)}'
            f'<div class="row">{_button("save", "Save", quiet=False)}{more}</div>{note}</form></section>')


def _main_section(cfg, note):
    head = '<form method="POST" action="/telegram"><input type="hidden" name="bot" value="main"><h2>Main bot</h2>'
    if tg.tg_systemd_active():
        # managed outside this page: no Save & start / Stop (a second bridge on the same
        # token would fight the live one for updates)
        return (f'{head}<p class="sub">Status: <b style="color:#3fb950">running</b> (systemd). Managed by the '
                f'systemd service <code>{escape(tg.TG_SYSTEMD_UNIT)}</code> on this server — start/stop it '
                f'there, not here.</p><div class="row">{_button("test", "Send test")}</div>{note}</form>')
    status = ('<b style="color:#3fb950">running</b>' if tg.tg_running()
              else '<b style="color:#8b949e">stopped</b>')
    token = cfg.get("token") or ""
    more = _button("test", "Send test") + _button("stop", "Stop") if token else ""
    return (f'{head}<p class="sub">Pick a terminal with /use and talk to it. Status: {status}</p>'
            f'{_token_field("main", token)}'
            '<label for="o">Your Telegram user id (from @userinfobot)</label>'
            f'<input id="o" name="owner" value="{escape(str(cfg.get("owner") or ""))}" '
            'placeholder="123456789" inputmode="numeric">'
            f'<div class="row">{_button("start", "Save &amp; start", quiet=False)}{more}</div>{note}</form>')


def tg_render(msg="", where="main"):
    cfg = tg.tg_load()

    def note(role):
        kind = "err" if isinstance(msg, tg_bots.Refused) else "ok"
        return f'<p class="{kind}" role="status">{escape(msg)}</p>' if msg and role == where else ""
    return (_AUTH_HEAD.replace("</head>", TG_CSS + "</head>") + '<div class="card"><h1>📲 Telegram</h1>'
            '<p class="sub" style="margin-bottom:20px">Drive your agents from your phone. One bot is enough; '
            'two more can take questions and notifications out of its chat.</p>'
            + _main_section(cfg, note("main")) + _section("questions", cfg, note("questions"))
            + _section("notify", cfg, note("notify"))
            + '<p style="text-align:center;margin:20px 0 0"><a href="/">&larr; back to dashboard</a></p>'
            '</div></body></html>')


def tg_post(form):
    """One press of a button on the page: (which bot's section, what to say there)."""
    role, action = form.get("bot", "main"), form.get("action", "")
    if role not in tg_bots.KEYS:
        return "main", tg_bots.Refused("No such bot.")
    if action == "test":
        return role, bots.tg_test_bot(role)
    if role == "main":
        return role, tg.tg_action(action or "start", form.get("token", "").strip(), form.get("owner", "").strip())
    if action == "remove":
        return role, bots.tg_remove_bot(role)
    return role, bots.tg_set_bot(role, form.get("token", ""))
