#!/usr/bin/env python3
"""A real browser's first visit to a fresh server install, then more loads of the page. Fails on any file
the server refuses and when the "Getting started" terminal is not on screen.

    python3 tests/install/first_visit.py https://127.0.0.1:8765 '/login?setup=…' [--loads 20]

From 2.11.0 to 2.13.0 page loads lost some of their scripts to 502s (a load opens dozens of connections at
once, the servers let 5 wait), and nothing here saw it: smoke.py asked for the files one by one. Needs
Playwright with Chromium."""
import argparse
import sys

from playwright.sync_api import TimeoutError as Late
from playwright.sync_api import sync_playwright

PASSWORD = "first-visit-123"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("setup", help="the first-run link's path, /login?setup=…")
    ap.add_argument("--loads", type=int, default=20)
    a = ap.parse_args()
    base, failed = a.base.rstrip("/"), 0

    def check(name, ok, detail=""):
        nonlocal failed
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"  {detail}"), flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        refused = []

        def visit(**kw):
            ctx = browser.new_context(ignore_https_errors=True, viewport={"width": 1400, "height": 900}, **kw)
            page = ctx.new_page()
            page.on("response", lambda r: r.status >= 500 and refused.append(
                f"{r.status} {r.url[len(base):].split('?')[0]}"))
            return ctx, page

        ctx, page = visit()
        page.goto(base + a.setup)
        page.fill("#p", PASSWORD)
        page.fill("#p2", PASSWORD)
        with page.expect_navigation():
            page.click("button[type=submit]")
        try:
            page.get_by_text("Getting started", exact=True).first.wait_for(timeout=20000)
            shown = True
        except Late:
            shown = False
        page.wait_for_timeout(2000)
        check("first visit: no file refused", not refused, refused)
        check('first visit: the "Getting started" terminal is on screen', shown,
              page.locator("body").inner_text()[:300])
        state = ctx.storage_state()
        ctx.close()

        bad = {}
        for i in range(a.loads):
            refused.clear()
            ctx, page = visit(storage_state=state)
            page.goto(base + "/")
            page.wait_for_timeout(1000)
            if refused:
                bad[i + 1] = list(refused)
            ctx.close()
        check(f"{a.loads} more loads: no file refused", not bad,
              f"{len(bad)} loads with refused files, {sum(map(len, bad.values()))} files, the first: "
              f"{next(iter(bad.values()), None)}")
        browser.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
