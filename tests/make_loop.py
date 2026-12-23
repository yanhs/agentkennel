#!/usr/bin/env python3
"""Render the first thing a stranger sees (README top, agentkennel.com's first screen): a short
silent loop from STAGED data. One story, four captions:
  1. several agents at work; one stops and asks you something;
  2. its question is on the board, under For you; you press a button;
  3. the answer is typed into that agent's terminal and it goes on;
  4. another agent's question, answered with a button in Telegram.

    python3 tests/make_loop.py [--out DIR] [--keep]

Writes DIR/loop.gif (README), loop.mp4 + loop.webm (site), loop-poster.webp (frame 0) and the
stills in STILLS (desktop and phone, dark and light). The board is the real one: the click goes
through its own server code; only the typing into a terminal is replaced (there is no terminal).
Same staged data and helpers as make_demo.py / make_screenshots.py; Cyrillic fails the run."""
from __future__ import annotations

import html
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_demo as md  # noqa: E402
import make_hero as mh  # noqa: E402
import make_screenshots as ms  # noqa: E402

W, H = 1200, 682            # captured at 2x; the site's frame is 1600x910, the same shape
SITE_W, SITE_H, GIF_W = 1600, 910, 1000
FPS, GIF_FPS = 13, 10
ASKER, QID = "3f9a1c07", "q3a91c"
STILLS = ("question-board-dark.png", "question-board-light.png", "question-phone-dark.png",
          "question-phone-light.png", "question-telegram.png")

TOOL = ('<span class="dot">&#9679;</span> <span class="tool">Bash</span><span class="arg">({})</span>')
RES = '  <span class="dim">&#9151;  </span>{}'
CAPTION_CSS = """#demo-cap{font-size:27px!important;padding:14px 22px 14px 18px!important;left:50%!important;
  transform:translateX(-50%);bottom:26px!important;white-space:nowrap}
#demo-cap small{font-size:23px!important}#demo-cap i{width:11px!important;height:11px!important}"""


def term_lines(term, *lines: str) -> None:
    for h in lines:
        term.evaluate(mh.LINE_JS, h)


def board_font(pg) -> None:
    """The board uses the visitor's system font; this machine has none of the usual ones, Inter is the closest."""
    fr = next(f for f in pg.frames if "/tasks" in f.url)
    fr.add_style_tag(content="@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');"
                             "body,button,input,select{font-family:Inter,sans-serif!important}")
    fr.wait_for_function("() => document.fonts.ready.then(() => document.fonts.check('600 14px Inter'))")


def open_board(b, base, **kw):
    """The dashboard with the Tasks tab open on the For you questions."""
    ctx, pg, errs = ms.open_dashboard(b, base, **kw)
    (pg.tap if kw.get("mobile") else pg.click)("#tasksBtn")
    fr = pg.frame_locator("#wrap iframe")
    fr.locator("#asks .ask").first.wait_for()
    board_font(pg)
    ms.settle(pg)
    return ctx, pg, errs


# ───────────────────────────────────────────────────────── telegram ──
FOOT = "\n\n«Scraper rate limits» · a9e61c34"


def tg_messages(asks: list[dict]) -> list[list[str]]:
    """The chat's states: the question with its buttons; tapped; the agent goes on."""
    q = next(x for x in asks if x["aid"] == "a9e61c34")
    import asks_cli
    said = asks_cli._tg_text(q) + FOOT                    # the bot's own words
    ask = md.tg_in(said, "14:02", kb=q["options"])
    tapped = md.tg_in(said + "\n\n✅ " + q["options"][0], "14:02")
    reply = md.tg_in("@@", "14:03").replace("@@", (
        "<b>The scraper runs again.</b><br>• 40,000 requests a day fit the new plan<br>"
        "• <code>pytest -q</code>: 31 passed<br>• next full run: tonight at 02:00<br><br>"
        + html.escape(FOOT.strip())))
    return [[ask], [tapped], [tapped, reply]]


TG_CSS = md.TG_EXTRA_CSS + "code{font:13px 'JetBrains Mono',monospace;color:#b3402f}"


def build(film, out: Path) -> None:
    lst = film.dir / "frames.txt"
    lst.write_text("".join(f"file '{p.name}'\nduration {d:.4f}\n" for p, d in film.frames)
                   + f"file '{film.frames[-1][0].name}'\n")
    src = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst)]
    site = f"fps={FPS},scale={SITE_W}:{SITE_H}:flags=lanczos,format=yuv420p"
    md.run([*src, "-vf", site, "-c:v", "libx264", "-preset", "veryslow", "-crf", "26", "-tune", "stillimage",
            "-movflags", "+faststart", "-an", str(out / "loop.mp4")])
    md.run([*src, "-vf", site, "-c:v", "libvpx-vp9", "-crf", "36", "-b:v", "0", "-row-mt", "1", "-an",
            str(out / "loop.webm")])
    md.run([*src, "-lavfi", f"fps={GIF_FPS},scale={GIF_W}:-2:flags=lanczos,split[a][b];"
            "[a]palettegen=max_colors=160:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
            "-loop", "0", str(out / "loop.gif")])
    from PIL import Image
    Image.open(film.frames[0][0]).convert("RGB").resize((SITE_W, SITE_H), Image.LANCZOS).save(
        out / "loop-poster.webp", quality=86, method=6)


def desktop(b, base, film, asks_path: Path) -> None:
    every = json.loads(asks_path.read_text())["asks"]
    asks_path.write_text(json.dumps({"asks": [q for q in every if q["id"] != QID]}))
    status = {}
    ctx, pg, errs = ms.open_dashboard(b, base, width=W, height=H)

    def lib(route):
        if route.request.method != "GET":
            return route.fallback()
        rows = [(s, n, a, status.get(s, st), ago, ar) for s, n, a, st, ago, ar in ms.SESSIONS]
        route.fulfill(status=200, content_type="application/json", body=json.dumps(ms.library_payload(False, rows)))
    pg.route(re.compile(r"/api/library(/|\?|$)"), lib)

    def look(st: str) -> None:
        status[ASKER] = st
        pg.evaluate(mh.STATUS_JS, [ASKER, st])
        pg.evaluate("s => { document.getElementById('tInfo').innerHTML = '<b>Auth: refresh tokens</b> &mdash; ' + s; }", st)

    pg.click(f'#list .card[data-sid="{ASKER}"] .proj')
    pg.frame_locator("#wrap iframe").locator(".box").wait_for()
    term = next(f for f in pg.frames if f"arg={ASKER}" in f.url)
    ms.settle(pg)
    md.overlay(pg)
    pg.add_style_tag(content=CAPTION_CSS)

    # 1. at work, then the question
    md.caption(pg, "Your Claude Code agents, on your own server")
    for i in range(24):
        if i == 10:
            md.term_add(term, *md.NEW_AUTH_LINES[1])
        md.term_spin(term, i, 38 + i // 7, f"{1.2 + i * 0.03:.1f}k")
        film.shot(pg, 2 / FPS)
    md.caption(pg, "One of them needs a decision")
    md.term_add(term, TOOL.format("./deploy.sh staging"), RES.format('<span class="ok">staging is up</span>'))
    film.shot(pg, 0.6)
    md.term_add(term, TOOL.format('tracker.py ask &quot;Deploy to production now?&quot; --options &quot;Deploy now|Wait for Monday&quot;'),
                RES.format('<span class="dim">q3a91c is on the board, under For you</span>'))
    term.evaluate(mh.LAST_JS, '<span class="or">&#x273B;</span> <span class="dim">Waiting for your answer</span>')
    look("idle")
    asks_path.write_text(json.dumps({"asks": every}))
    pg.wait_for_timeout(4500)                             # the list's own poll draws the dot green
    film.shot(pg, 2.2)
    ms.check_english(pg, "asks")

    screen = term.evaluate("() => document.body.innerHTML")

    # 2. the board
    x, y = md.cursor_to(pg, film, "#tasksBtn", steps=8)
    md.ring(pg, film, x, y)
    pg.click("#tasksBtn")
    board = pg.frame_locator("#wrap iframe >> visible=true")
    button = board.locator(f'.ask[data-id="{QID}"] .ask-opt').first
    button.wait_for()
    board_font(pg)
    ms.settle(pg)
    md.caption(pg, "Every question is on one board.", "Answer with a button")
    film.shot(pg, 2.2)
    box = button.bounding_box()
    x, y = md.cursor_to(pg, film, (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2), steps=10)
    md.ring(pg, film, x, y)
    button.click()
    board.locator(f'.ask[data-id="{QID}"] .ask-opt').first.wait_for(state="detached")
    pg.wait_for_timeout(700)
    film.shot(pg, 1.5)
    ms.check_english(pg, "answered")

    # 3. back in the terminal
    import asks
    q = next(a for a in json.loads(asks_path.read_text())["asks"] if a["id"] == QID)
    assert q["status"] == "answered" and q["answer"] == "Deploy now", q
    line = html.escape(asks.typed_line(q, q["answer"]))
    x, y = md.cursor_to(pg, film, f'#list .card[data-sid="{ASKER}"] .proj', steps=8)
    md.ring(pg, film, x, y)
    pg.click(f'#list .card[data-sid="{ASKER}"] .proj')
    pg.frame_locator("#wrap iframe >> visible=true").locator(".box").wait_for()
    term = next(f for f in pg.frames if f"arg={ASKER}" in f.url)      # opened anew: the same screen again
    term.evaluate("h => { document.body.innerHTML = h; }", screen)
    term.evaluate(mh.LAST_JS, "&nbsp;")
    term_lines(term, "&nbsp;", f'<span class="dim">&gt;</span> <span class="u">{line}</span>', "&nbsp;")
    pg.wait_for_timeout(500)
    md.hide_cursor(pg)
    look("working")
    md.caption(pg, "The agent gets your answer and goes on")
    film.shot(pg, 1.5)
    term_lines(term, TOOL.format("./deploy.sh production"))
    film.shot(pg, 1.0)
    term_lines(term, RES.format('<span class="ok">live</span><span class="dim"> &middot; 3 of 3 health checks pass</span>'), "&nbsp;",
               '<span class="dot">&#9679;</span> Deployed. Refresh tokens now rotate in production.')
    film.shot(pg, 2.0)
    ms.check_english(pg, "goes on")
    ctx.close()
    ms.PROBLEMS.extend(f"desktop: pageerror {e}" for e in errs)


def telegram(b, film, states) -> None:
    sctx = b.new_context(viewport={"width": W, "height": H}, device_scale_factor=ms.SCALE)
    stage = sctx.new_page()
    stage.set_content(md.STAGE_HTML % {"w": W, "h": H})
    stage.add_style_tag(content=".side b{font-size:44px}.side{font-size:25px;width:560px}")
    stage.evaluate("() => document.fonts.ready")
    md.overlay(stage)
    stage.add_style_tag(content=CAPTION_CSS + "#demo-cap{left:70px!important;transform:none}")
    tw, th, k = 420, 720, 0.88
    tctx = b.new_context(viewport={"width": tw, "height": th}, device_scale_factor=ms.SCALE)
    tg = tctx.new_page()
    tg.set_content(ms.tg_frame([], "14:02"))
    tg.add_style_tag(content=TG_CSS)
    side = "<b>Away from the desk?</b>Agents ask in Telegram too. Tap a button, or reply by text or voice."

    def show(msgs, dur, hit=False):
        tg.evaluate("([h, hit]) => { document.querySelector('.chat').innerHTML = h;"
                    " if (hit) document.querySelector('.kbtn').classList.add('hit'); }", ["".join(msgs), hit])
        tg.wait_for_timeout(120)
        md.stage_show(stage, [(md.data_url(tg.screenshot()), int(tw * k), int(th * k))], side)
        film.shot(stage, dur)

    md.caption(stage, "Or answer from your phone")
    show(states[0], 2.4)
    kb, img = tg.locator(".kbtn").first.bounding_box(), stage.locator(".dev img").bounding_box()
    md.ring(stage, film, img["x"] + (kb["x"] + kb["width"] / 2) * k, img["y"] + (kb["y"] + kb["height"] / 2) * k)
    show(states[0], 0.3, hit=True)
    show(states[1], 1.0)
    show(states[2], 3.2)
    ms.check_english(tg, "telegram")
    ms.check_english(stage, "stage")
    tctx.close()
    sctx.close()


def stills(b, base, out: Path, states) -> None:
    for name in STILLS[:4]:
        theme, phone = name.rsplit("-", 1)[1][:-4], "phone" in name
        size = {"width": 390, "height": 844, "mobile": True, "tasks_open": False} if phone else {"width": W, "height": 675}
        ctx, pg, errs = open_board(b, base, theme=theme, color_scheme=theme, **size)
        pg.screenshot(path=str(out / name))
        ms.check_english(pg, name)
        ms.shrink(out / name)
        ctx.close()
        ms.PROBLEMS.extend(f"{name}: pageerror {e}" for e in errs)
    ctx = b.new_context(viewport={"width": 420, "height": 300}, device_scale_factor=ms.SCALE)
    pg = ctx.new_page()
    more = md.tg_in("❓ Decision q8c41d: Two versions of the landing page are ready. Which one goes live?\n"
                    "Tap an answer, or reply with your own.\n\n«Landing page redesign» · 5d07b3f8", "14:05", kb=["The short one", "The one with the video"])
    pg.set_content(ms.tg_frame(states[2] + [more], "14:05"))
    pg.add_style_tag(content="code{font:13px 'JetBrains Mono',monospace;color:#b3402f}")
    pg.wait_for_timeout(300)
    pg.screenshot(path=str(out / STILLS[4]), full_page=True)
    ms.check_english(pg, STILLS[4])
    ms.shrink(out / STILLS[4])
    ctx.close()


def check_fonts(b) -> None:
    """The panel's web fonts must load: without them every frame is in a fallback font."""
    pg = b.new_page()
    pg.set_content("<link rel=stylesheet href='https://fonts.googleapis.com/css2?family=Inter&display=swap'>"
                   "<p style='font-family:Inter'>x</p>", wait_until="load")
    pg.wait_for_timeout(1500)
    if not pg.evaluate("() => [...document.fonts].some(f => f.status === 'loaded')"):
        raise SystemExit("make_loop: Google Fonts did not load (no network here?)")
    pg.close()


def main() -> int:
    from playwright.sync_api import sync_playwright
    argv = sys.argv[1:]
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else Path(tempfile.mkdtemp(prefix="loop-"))
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="agentkennel-loop-"))
    state = work / "state.json"
    state.write_text(json.dumps(ms.board_state()))
    asks_path = work / "asks.json"
    every = ms.asks_state()
    asks_path.write_text(json.dumps(every))
    base = ms.start_server(state)
    import asks_deliver                                   # on the path since start_server
    asks_deliver.deliver = lambda aid, line: (True, "")     # staged: there is no terminal to type into
    states = tg_messages(every["asks"])
    film = md.Film(work)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--font-render-hinting=none"])
        check_fonts(b)
        stills(b, base, out, states)
        desktop(b, base, film, asks_path)
        telegram(b, film, states)
        b.close()
    if ms.PROBLEMS:
        print("PROBLEMS:\n  " + "\n  ".join(ms.PROBLEMS))
        return 1
    build(film, out)
    print(f"{len(film.frames)} frames, {film.seconds:.1f} s")
    for f in sorted(out.iterdir()):
        if f.is_file():
            print(f"  {f.name}: {f.stat().st_size // 1024} KB")
    if "--keep" in argv:
        print("frames kept in", work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
