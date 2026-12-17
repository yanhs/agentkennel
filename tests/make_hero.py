#!/usr/bin/env python3
"""Render the landing's hero loop (agentkennel.com, first screen) from STAGED data.

The SAME frame as the hero screenshot (make_screenshots.py's dashboard.png: the
"Auth: refresh tokens" terminal selected), brought to life quietly, nothing else:
  - the selected agent works on: the spinner ticks, two tool calls land, its reply
    streams in line by line, then "Worked for 43s";
  - in the list one agent starts (green -> amber) and the selected one finishes
    (amber -> green, the top bar says idle);
  - the last 0.4 s fade back to frame 0, so the loop has no jump.
No cursor, no captions, no tab switches, no audio.

    python3 tests/make_hero.py [--out DIR] [--keep]

Writes DIR/hero.mp4 (H.264 yuv420p, faststart, <= 1 MB), DIR/hero.webm (VP9, when
it fits too) and DIR/hero-poster.webp = frame 0 (the reduced-motion picture and the
video's first paint). Frames are 2x screenshots, scaled to OUT_W with lanczos; the
dashboard's CSS animations (the amber dots' pulse) run on the film's clock, so every
frame is reproducible. Every page is checked for Cyrillic; any hit fails the run.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_screenshots as ms  # noqa: E402
import make_demo as md  # noqa: E402

W, H = 1440, 819            # CSS px (2x capture: 2880x1638 -> 1600x910, exactly 16:9.1)
OUT_W, OUT_H = 1600, 910
FPS = 25
TOTAL = 8.0                 # seconds; a multiple of the 2 s dot pulse, so its phase loops too
FADE = 0.4                  # the last FADE seconds cross-fade back to frame 0
TICK = 3                    # the spinner moves every TICK video frames (0.12 s, like Claude Code)
MAX_BYTES = 1_000_000
SEL, STARTS = "3f9a1c07", "8b2e4d10"     # the selected agent; the idle one that starts working

TOOL_LINES = md.NEW_AUTH_LINES          # Write(tests/test_sessions_api.py), Bash(pytest …) -> 6 passed
REPLY = [
    "&nbsp;",
    '<span class="dot">&#9679;</span> Done. Users can now see and revoke their devices:',
    "  - GET /auth/sessions lists every signed-in device with its last use",
    "  - DELETE /auth/sessions/{id} signs one device out; revoking all signs out everywhere",
    '  - 6 new tests; the full suite is green: <span class="ok">132 passed</span>',
]
WORKED = '<span class="or">&#x273B;</span> <span class="dim">Worked for 43s</span>'

# (time in s, what) — the reply's lines arrive one by one, then the agent is done
EVENTS = [
    (0.9, ("status", STARTS, "working")),
    (1.3, ("tool", 0)),
    (2.5, ("tool", 1)),
    (3.6, ("line", 0)), (3.6, ("line", 1)),
    (3.96, ("line", 2)), (4.32, ("line", 3)), (4.68, ("line", 4)),
    (5.2, ("done",)),
]

# every CSS animation/transition of the dashboard paused and set to the film's clock
CLOCK_JS = """(T) => { for (const a of document.getAnimations()) { a.pause();
    if (a instanceof CSSTransition) { if (a._t0 === undefined) a._t0 = T; a.currentTime = T - a._t0; }
    else a.currentTime = T; } }"""
STATUS_JS = """([sid, st]) => { const d = document.querySelector('#list .card[data-sid="' + sid + '"] .dot');
    d.className = 'dot ' + st; d.title = st === 'working' ? 'loaded, working' : 'loaded, idle'; }"""
LINE_JS = """(h) => { const box = document.querySelector('body > div:first-child');
    const ls = box.querySelectorAll('.l'); const gap = ls[ls.length - 2];
    const d = document.createElement('div'); d.className = 'l'; d.innerHTML = h; box.insertBefore(d, gap); }"""
LAST_JS = """(h) => { const ls = document.querySelectorAll('body > div:first-child > .l');
    ls[ls.length - 1].innerHTML = h; }"""


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def stage(b, base, status: dict):
    """The dashboard exactly as dashboard.png has it; /api/library answers with `status` applied, so the
    4 s poll re-renders the same dots the film shows."""
    ctx, pg, errs = ms.open_dashboard(b, base, width=W, height=H)

    def lib(route):
        if route.request.method != "GET":
            return route.fallback()
        q = urlparse(route.request.url).query
        sess = [(sid, n, a, status.get(sid, st), ago, ar) for sid, n, a, st, ago, ar in ms.SESSIONS]
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(ms.library_payload("archived=1" in q, sess)))
    pg.route(re.compile(r"/api/library(/|\?|$)"), lib)     # later routes win
    pg.click(f'#list .card[data-sid="{SEL}"] .proj')
    pg.wait_for_selector("#wrap iframe")
    pg.frame_locator("#wrap iframe").locator(".box").wait_for()
    ms.settle(pg)
    term = next(f for f in pg.frames if f"arg={SEL}" in f.url)
    return ctx, pg, errs, term


def film(pg, term, status: dict, shots: Path) -> list[Path]:
    """One PNG path per video frame (repeats where nothing moved), the fade excluded."""
    n = round((TOTAL - FADE) * FPS)
    seq: list[Path] = []
    events = list(EVENTS)
    done = False
    tok = 1.2
    last = None
    for k in range(n):
        t = k / FPS
        fired = False
        while events and events[0][0] <= t + 1e-9:
            _, ev = events.pop(0)
            fired = True
            if ev[0] == "status":
                status[ev[1]] = ev[2]
                pg.evaluate(STATUS_JS, [ev[1], ev[2]])
            elif ev[0] == "tool":
                md.term_add(term, *TOOL_LINES[ev[1]])
                tok += 0.4
            elif ev[0] == "line":
                term.evaluate(LINE_JS, REPLY[ev[1]])
            elif ev[0] == "done":
                done = True
                status[SEL] = "idle"
                term.evaluate(LAST_JS, WORKED)
                pg.evaluate(STATUS_JS, [SEL, "idle"])
                pg.evaluate("() => { document.getElementById('tInfo').innerHTML ="
                            " '<b>Auth: refresh tokens</b> &mdash; idle'; }")
        if k == 0 or fired or k % TICK == 0:
            if k and not done:
                md.term_spin(term, k // TICK, 38 + int(t), f"{tok + 0.05 * t:.1f}k")
            pg.evaluate(CLOCK_JS, t * 1000)
            last = shots / f"s{k:04d}.png"
            pg.screenshot(path=str(last))
        seq.append(last)
    return seq


def scaled(src: Path, cache: dict):
    from PIL import Image
    if src not in cache:
        cache[src] = Image.open(src).convert("RGB").resize((OUT_W, OUT_H), Image.LANCZOS)
    return cache[src]


def sequence(seq: list[Path], work: Path) -> Path:
    """frames/%04d.png at OUT_W x OUT_H: the film, then the fade (smoothstep) back to frame 0, whose last
    frame IS frame 0, so the loop's seam is a repeated frame, not a jump."""
    from PIL import Image
    out = work / "seq"
    out.mkdir()
    cache: dict = {}
    for i, p in enumerate(seq):
        dst = out / f"{i:04d}.png"
        if i and seq[i - 1] == p:
            shutil.copyfile(out / f"{i - 1:04d}.png", dst)
        else:
            scaled(p, cache).save(dst)
    first, end = scaled(seq[0], cache), scaled(seq[-1], cache)
    fade_n = round(FADE * FPS)
    for j in range(1, fade_n + 1):
        x = j / fade_n
        Image.blend(end, first, x * x * (3 - 2 * x)).save(out / f"{len(seq) + j - 1:04d}.png")
    return out


def encode(seq_dir: Path, out: Path) -> dict:
    src = ["-framerate", str(FPS), "-i", str(seq_dir / "%04d.png")]
    res = {}
    mp4 = out / "hero.mp4"
    for crf in range(24, 40, 2):
        run(["ffmpeg", "-y", "-loglevel", "error", *src, "-c:v", "libx264", "-preset", "veryslow",
             "-crf", str(crf), "-tune", "stillimage", "-profile:v", "high", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", "-an", str(mp4)])
        if mp4.stat().st_size <= MAX_BYTES:
            res["mp4"] = (crf, mp4.stat().st_size)
            break
    else:
        raise SystemExit(f"hero.mp4 is {mp4.stat().st_size} bytes even at crf {crf}")
    webm = out / "hero.webm"
    run(["ffmpeg", "-y", "-loglevel", "error", *src, "-c:v", "libvpx-vp9", "-crf", "36", "-b:v", "0",
         "-row-mt", "1", "-deadline", "good", "-cpu-used", "2", "-pix_fmt", "yuv420p", "-an", str(webm)])
    if webm.stat().st_size > MAX_BYTES:
        webm.unlink()
    else:
        res["webm"] = webm.stat().st_size
    return res


def main() -> int:
    from playwright.sync_api import sync_playwright

    argv = sys.argv[1:]
    keep = "--keep" in argv
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else Path(tempfile.mkdtemp(prefix="hero-"))
    if not shutil.which("ffmpeg"):
        print("ffmpeg is required")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="agentkennel-hero-"))
    shots = work / "shots"
    shots.mkdir()
    state_path = work / "state.json"
    state_path.write_text(json.dumps(ms.board_state(), ensure_ascii=False))
    base = ms.start_server(state_path)
    print("serving", base, "work in", work)

    status: dict = {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx, pg, errs, term = stage(b, base, status)
        ms.check_english(pg, "hero start")
        seq = film(pg, term, status, shots)
        ms.check_english(pg, "hero end")
        ms.PROBLEMS.extend(f"hero: pageerror {e}" for e in errs)
        ctx.close()
        b.close()
    if ms.PROBLEMS:
        print("PROBLEMS:\n  " + "\n  ".join(ms.PROBLEMS))
        return 1

    seq_dir = sequence(seq, work)
    from PIL import Image
    Image.open(seq_dir / "0000.png").save(out / "hero-poster.webp", quality=86, method=6)
    res = encode(seq_dir, out)
    frames = len(list(seq_dir.glob("*.png")))
    print(f"frames {frames} = {frames / FPS:.2f} s at {FPS} fps, {OUT_W}x{OUT_H}, "
          f"{len(set(seq))} distinct shots")
    print(f"  {out / 'hero.mp4'}: {res['mp4'][1]} bytes (crf {res['mp4'][0]})")
    if "webm" in res:
        print(f"  {out / 'hero.webm'}: {res['webm']} bytes")
    print(f"  {out / 'hero-poster.webp'}: {(out / 'hero-poster.webp').stat().st_size} bytes")
    if keep:
        print("frames kept in", seq_dir)
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
