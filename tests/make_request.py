#!/usr/bin/env python3
"""Render agentkennel.com's first screen: a short silent loop for somebody who has never seen the
product, from STAGED data. Three captions, one story:
  1. a request in plain words is typed: on a phone into the panel's text field, sent with its button;
     on a computer into Claude Code's own box, sent with Enter (the panel shows its field on phones only);
  2. the agent works: its short list of steps, ticked one by one;
  3. it answers with a link; the link opens the web page it made.

    python3 tests/make_request.py [--out DIR] [--keep]

Writes DIR/request.mp4 + .webm + .gif + request-poster.webp (frame 0) and the same four named
request-phone.* for narrow screens. The panel is the real web/ page and the keys go through its own
code; the terminal behind it (request_pages.py) is staged, and so is the time it takes. Helpers are
make_loop.py's; Cyrillic fails the run."""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_demo as md  # noqa: E402
import make_hero as mh  # noqa: E402
import make_loop as ml  # noqa: E402
import make_screenshots as ms  # noqa: E402
import request_pages as rp  # noqa: E402

W, H, STRIP = 960, 492, 54            # a computer: larger than life-size on the site, so it reads
PW, PH, PSTRIP = 360, 591, 92         # a phone
SID = "6b1f3c9e"
SESSIONS = [                          # id, name, active, status, last used (s ago), archived
    (SID, "Bakery website", True, "idle", 30, False),
    ("3f9a1c07", "Sales report", True, "working", 60, False),
    ("8b2e4d10", "Newsletter", True, "idle", 600, False),
    ("c41d9e2a", "Sort my photos", True, "working", 120, False),
    ("a9e61c34", "Booking form", False, "off", 3 * 3600, False),
]
BEFORE = "Make a web page"            # typed already in frame 0: the still says what the picture is about
STEPS = ("Read your menu and opening hours", "Design the page", "Put it online")
DOING = ("Reading your menu", "Designing the page", "Putting it online")
SAY = ("Ask for what you need, in plain words", "The agent does the work, step by step",
       "Done: here is your page")
STRIP_CSS = """i{all:unset;flex:none;width:1.45em;height:1.45em;border-radius:50%;background:#818cf8;color:#14142a;
  text-align:center;font:600 .82em/1.45em Inter,sans-serif}span{text-wrap:balance}"""
ZOOM = {True: 1.5, False: 1.22}       # phone, computer: the camera moves in on the text field for the typing
KEY_JS = """on => { let k = document.getElementById('enterKey');
  if (!k) { k = document.createElement('div'); k.id = 'enterKey'; k.textContent = 'Enter \\u21b5'; document.body.append(k);
    k.style.cssText = 'position:fixed;right:20px;bottom:74px;z-index:2147483000;padding:9px 17px;border-radius:9px;'
      + 'background:#818cf8;color:#14142a;font:600 19px Inter,sans-serif;box-shadow:0 5px 0 #4f56b8'; }
  k.style.display = on ? 'block' : 'none'; }"""


class Story(ml.Loop):
    """make_loop's film in this story's sizes, its caption numbered."""
    caret = "initial"

    def __init__(self, workdir: Path, b, phone: bool):
        md.Film.__init__(self, workdir)
        self.phone, self.strip, self.zoom = phone, None, 1.0
        size = {"width": PW, "height": PSTRIP} if phone else {"width": W, "height": STRIP}
        self.page = b.new_context(viewport=size, device_scale_factor=ms.SCALE).new_page()
        self.page.set_content(ml.STRIP_HTML.replace("SIZE", "23px" if phone else "26px"), wait_until="load")
        self.page.add_style_tag(content=STRIP_CSS)

    def lens(self, pic):
        if self.zoom == 1:
            return pic
        from PIL import Image
        w, h = pic.width / self.zoom, pic.height / self.zoom
        x = 0 if self.phone else pic.width - w                     # the bottom corner where the field is stays in view
        return pic.resize(pic.size, Image.LANCZOS, box=(x, pic.height - h, x + w, pic.height))

    def move(self, pg, to: float, steps: int = 7) -> None:
        start = self.zoom
        for i in range(1, steps + 1):
            f = i / steps
            self.zoom = start + (to - start) * f * f * (3 - 2 * f)
            self.shot(pg, 1 / ml.FPS)

    def scene(self, n: int) -> None:
        self.page.evaluate("n => { document.querySelector('i').textContent = n; }", n)
        self.say(SAY[n - 1])


def open_panel(b, base, film):
    """The panel with the bakery's terminal open; look(status) moves its dot and the top bar."""
    status = {}
    ctx, pg, errs = ms.open_dashboard(b, base, width=PW if film.phone else W, height=PH if film.phone else H,
                                      mobile=film.phone, tasks_open=False, sessions=SESSIONS)

    def lib(route):
        if route.request.method != "GET":
            return route.fallback()
        rows = [(s, n, a, status.get(s, st), ago, ar) for s, n, a, st, ago, ar in SESSIONS]
        route.fulfill(status=200, content_type="application/json", body=json.dumps(ms.library_payload(False, rows)))
    pg.route(re.compile(r"/api/library(/|\?|$)"), lib)
    pg.route(re.compile(r"/sess/"), lambda r: r.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=rp.TERMINAL))

    def look(st: str) -> None:
        status[SID] = st
        pg.evaluate(mh.STATUS_JS, [SID, st])
        pg.wait_for_timeout(350)                          # the dot fades from colour to colour
        pg.evaluate("s => { document.getElementById('tInfo').innerHTML = '<b>Bakery website</b> &mdash; ' + s; }", st)

    pg.click(f'#list .card[data-sid="{SID}"] .proj')
    pg.frame_locator("#wrap iframe").locator(".box").wait_for()
    term = next(f for f in pg.frames if f"arg={SID}" in f.url)
    pg.add_style_tag(content="#sideFoot{visibility:hidden}")     # the version: it would go stale on the site
    ms.settle(pg)
    md.overlay(pg)
    return ctx, pg, errs, term, look


def ask(pg, film, term) -> None:
    """1. The request, letter by letter through the panel's own code, and sent."""
    film.scene(1)
    if film.phone:
        pg.tap("#mobText")
    else:
        term.evaluate("() => window.focus()")
    pg.keyboard.type(BEFORE)
    box = pg.frame_locator("#wrap iframe").locator(".box").bounding_box()
    field = pg.locator("#mobText").bounding_box() if film.phone else box
    pg.evaluate(rp.CALLOUT_JS, [[field[k] for k in ("x", "y", "width", "height")], box["y"] if film.phone else None])
    typed = BEFORE
    if film.phone:
        pg.evaluate("t => callText(t)", typed)
    film.shot(pg, 1.0)
    film.move(pg, ZOOM[film.phone])
    for c in rp.REQUEST[len(BEFORE):]:
        pg.keyboard.type(c)
        typed += c
        if film.phone:
            pg.evaluate("t => callText(t)", typed)
        film.shot(pg, 1 / ml.FPS)
    film.hold(0.7)
    if film.phone:
        film.move(pg, 1.0)
        ml.click(pg, film, "#mobSend")
    else:
        pg.evaluate(KEY_JS, True)
        film.shot(pg, 0.6)
        pg.keyboard.press("Enter")
        pg.evaluate(KEY_JS, False)
    pg.evaluate(rp.CALLOUT_JS, [None, None])
    assert term.evaluate("() => window.sent") == rp.REQUEST


def work(pg, film, term, look) -> None:
    """2. The list of steps, ticked one by one. The clock beside it jumps: a real run takes minutes."""
    look("working")
    if film.zoom != 1:
        film.shot(pg, 0.5)                                # sent: the field is empty, the request is in the conversation
        film.move(pg, 1.0)
    film.shot(pg, 0.8)
    film.scene(2)
    term.evaluate("() => add('&#9679; Sure. I will do it in three steps:')")
    tick = 0
    for step, (secs, turns) in enumerate(((9, 11), (48, 15), (96, 11))):
        rows = "".join(
            f'<div class="l i"><span class="{c}">{mark} {name}</span></div>'
            for i, name in enumerate(STEPS)
            for mark, c in [("<span class=ok>&#10004;</span>", "was") if i < step else
                            ("&#9724;", "b") if i == step else ("&#9723;", "dim")])
        for k in range(turns):
            clock = secs + k // 5
            clock = f"{clock // 60}m {clock % 60}s" if clock > 59 else f"{clock}s"
            term.evaluate("h => live(h)", f'{rows}<div class="l"></div><div class="l"><span class="or">{md.SPIN[tick % 6]} '
                                          f'{DOING[step]}&hellip;</span> <span class="dim">({clock})</span></div>')
            tick += 1
            film.shot(pg, 2 / ml.FPS)


def result(pg, film, term, look) -> None:
    """3. The answer, its link, the page behind it."""
    done = "".join(f'<div class="l i"><span class="ok">&#10004;</span> <span class="was">{s}</span></div>' for s in STEPS)
    term.evaluate("h => { live(''); $('log').insertAdjacentHTML('beforeend', h); add(); }", done)
    term.evaluate("u => add('&#9679; <span class=b>Your page is ready:</span> <span class=link>' + u + '</span>')", rp.LINK)
    term.evaluate("() => { add('  It has your menu and opening hours, and it fits a phone.'); add(); }")
    look("idle")
    film.scene(3)
    film.shot(pg, 2.2)
    pg.evaluate(rp.WINDOW_JS, [rp.BAKERY, rp.LINK, film.phone])
    page = next(f for f in pg.frames if f.parent_frame == pg.main_frame and f != term)
    page.locator(".m").wait_for()
    page.evaluate("() => document.fonts.load('800 40px \"Bricolage Grotesque\"').then(() => document.fonts.ready.then(() => 1))")
    pg.wait_for_timeout(400)
    link = pg.frame_locator("#wrap iframe").locator(".link").bounding_box()
    x, y = link["x"] + min(link["width"] / 2, 110), link["y"] + link["height"] / 2
    if not film.phone:
        md.cursor_to(pg, film, (x, y), steps=9)
    md.ring(pg, film, x, y)
    for i in range(1, 7):
        f = 1 - (1 - i / 6) ** 3
        pg.evaluate("([f, x, y]) => { const w = document.getElementById('web'); w.style.opacity = Math.min(1, f * 1.4);"
                    " w.style.transformOrigin = (x - w.offsetLeft) + 'px ' + (y - w.offsetTop) + 'px';"
                    " w.style.transform = 'scale(' + (0.3 + 0.7 * f) + ')'; }", [f, x, y])
        film.shot(pg, 1 / ml.FPS)
    md.hide_cursor(pg)
    film.shot(pg, 4.6)


def main() -> int:
    from playwright.sync_api import sync_playwright
    argv = sys.argv[1:]
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else Path(tempfile.mkdtemp(prefix="request-"))
    out.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="agentkennel-request-"))
    state = work_dir / "state.json"
    state.write_text(json.dumps(ms.board_state()))
    base = ms.start_server(state)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--font-render-hinting=none"])
        ml.check_fonts(b)
        for phone in (False, True):
            name = "phone" if phone else "wide"
            (work_dir / name).mkdir()
            ms.SCALE = 3 if phone else 2                  # room for the zoom
            film = Story(work_dir / name, b, phone)
            ctx, pg, errs, term, look = open_panel(b, base, film)
            ask(pg, film, term)
            work(pg, film, term, look)
            ms.check_english(pg, f"{name}: at work")
            result(pg, film, term, look)
            ms.check_english(pg, f"{name}: the result")
            ms.check_english(film.page, f"{name}: caption")
            ms.PROBLEMS.extend(f"{name}: pageerror {e}" for e in errs)
            ctx.close()
            ml.build(film, out, "request")
            print(f"{name}: {len(film.frames)} frames, {film.seconds:.1f} s")
        b.close()
    if ms.PROBLEMS:
        print("PROBLEMS:\n  " + "\n  ".join(ms.PROBLEMS))
        return 1
    for f in sorted(out.iterdir()):
        print(f"  {f.name}: {f.stat().st_size // 1024} KB")
    if "--keep" in argv:
        print("frames kept in", work_dir)
    else:
        shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
