"""The Chat page in Chromium against the real server.py: nothing scrolls sideways or overlaps
(1440, 390, 320; dark and light), buttons are big enough for a finger, and the flows: choose who to
talk to, write, answer a question; what is being typed survives a live update; a message that did
not arrive goes back into the field with the reason. Pictures go to $TALK_SHOTS when it is set."""
from __future__ import annotations

import os
import re
import sys
import time
from http.server import ThreadingHTTPServer
import importlib
import threading

import pytest

from tests.test_board_asks import Terms
from tests.test_talk import A, B, U1, home, rec, transcript   # noqa: F401
from tests.test_index_lib import FakeAPI, _open, site as panel   # noqa: F401
import asks
import talk
import talk_log

ANSWER = """The shop is **open** and three things changed:

1. New prices are on the site.
2. The old page now leads to the new one.

| Plan | Before | Now |
|---|---|---|
| Small | $19 | $29 |
| Large, with everything included | $49 | $59 |

```
curl -X POST https://example.com/very/long/line/that/never/ends?with=parameters&and=more
```
See https://example.com/a/very/long/address/without/any/spaces/in/it/that/must/wrap/somewhere."""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--font-render-hinting=none"])
        yield br
        br.close()


@pytest.fixture
def site(home, monkeypatch):   # noqa: F811
    monkeypatch.setenv("TRACKER_STATE", str(home / "state.json"))
    sys.modules.pop("server", None)
    srv = importlib.import_module("server")

    class Prefixed(srv.H):
        def do_GET(self):
            self.path = self.path.removeprefix("/tasks")
            super().do_GET()

        def do_POST(self):
            self.path = self.path.removeprefix("/tasks")
            super().do_POST()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Prefixed)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield home, f"http://127.0.0.1:{httpd.server_address[1]}/tasks/chat"
    httpd.shutdown()


def fill(home):   # noqa: F811
    talk.choose(A)
    now = time.time()
    iso = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - s))   # noqa: E731
    talk_log.add(A, "Good morning. Today: the new prices, then the photos.", now=now - 90000)
    talk_log.add(A, "Today: the site was updated twice. Nothing broke.", "notify", now=now - 80000)
    transcript(home, U1, [rec("user", '<pasted_content id="7b65">\nThe photos wait for the prices.\n</pasted_content id="7b65">'
                              "\n\n Why? How is the shop doing?", t=iso(4000), turnOrigin="human"),
                          rec("assistant", ANSWER, t=iso(3900))])
    q = asks.create(home / "state.json", "Which photo goes first?", A, "«Manager» · " + A, options=["Left", "Right"], now=now - 3000)
    asks.mark_telegram(home / "state.json", q["id"], "Left", now=now - 2900)
    asks.create(home / "state.json", "Raise the price of the large plan to $59 from Monday? Customers who already pay keep "
                "the old price.", B, "«Shop» · " + B, options=["Yes, from Monday", "No", "Later, ask me again after the holidays"], now=now - 60)


def shot(pg, name):
    if os.environ.get("TALK_SHOTS"):
        pg.screenshot(path=os.path.join(os.environ["TALK_SHOTS"], name + ".png"))


CHECK = """() => {
  const bad = [], W = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > W) bad.push('page scrolls sideways');
  const f = document.getElementById('feed');
  if (f.scrollWidth > f.clientWidth) bad.push('conversation scrolls sideways');
  const m = [...document.querySelectorAll('.msg')].map(e => e.getBoundingClientRect());
  for (let i = 1; i < m.length; i++) if (m[i].top < m[i-1].bottom - 1) bad.push('messages overlap ' + i);
  for (const b of document.querySelectorAll('.opt, #send, .own button, .own input')) {
    const r = b.getBoundingClientRect();
    if (r.height < 44 || r.width < 44) bad.push('small: ' + b.textContent);
    if (r.right > W || b.scrollWidth > b.clientWidth + 1) bad.push('cut: ' + b.textContent);
  }
  const w = document.getElementById('write').getBoundingClientRect();
  if (w.bottom > innerHeight + 1 || f.getBoundingClientRect().bottom > w.top + 1) bad.push('field is off');
  return bad;
}"""


@pytest.mark.parametrize("width,theme", [(1440, "dark"), (390, "dark"), (390, "light"), (320, "dark")])
def test_it_fits(site, browser, width, theme):
    home, url = site   # noqa: F811
    fill(home)
    pg = browser.new_page(viewport={"width": width, "height": 844})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('agentkennel-theme', '{theme}')")
    pg.goto(url)
    pg.wait_for_selector(".ask.open")
    assert pg.evaluate(CHECK) == []
    assert pg.locator(".ask.open .opt").last.is_visible()      # it opens at the newest message
    shot(pg, f"chat-{width}-{theme}-end")
    pg.evaluate("document.getElementById('feed').scrollTop = 0")
    shot(pg, f"chat-{width}-{theme}-top")
    pg.click("#state")                                         # "1 question waits": a tap goes to it
    assert pg.evaluate("document.querySelector('.ask.open').getBoundingClientRect().top < innerHeight - 200")
    assert pg.locator(".me blockquote").inner_text() == "The photos wait for the prices."
    assert "pasted_content" not in pg.locator("#feed").inner_text()
    assert "curl" not in pg.locator("#feed").inner_text() and not errors
    pg.close()


def test_the_count_leads_to_the_oldest_question_first(site, browser):
    home, url = site   # noqa: F811
    talk.choose(A)
    for i in range(3):
        asks.create(home / "state.json", f"Question number {i}?", A, "x", now=time.time() - 9000 + i * 3000)
        for k in range(12):
            talk_log.add(A, "news " * 30, now=time.time() - 8900 + i * 3000 + k)
    pg = browser.new_page(viewport={"width": 390, "height": 844})
    pg.goto(url)
    pg.wait_for_selector(".ask.open")
    for i in (0, 1, 2, 0):
        pg.click("#state")
        at = pg.evaluate(f"[...document.querySelectorAll('.ask.open')][{i}].getBoundingClientRect().top")
        assert 40 < at < 700, (i, at)
    pg.close()


def test_choose_write_and_answer(site, browser, monkeypatch):
    home, url = site   # noqa: F811
    terms = Terms(monkeypatch)
    sent = lambda: [x[1:] for x in terms.log if x[0] == "send"]    # noqa: E731
    pg = browser.new_page(viewport={"width": 390, "height": 844})
    pg.goto(url)
    pg.wait_for_selector("#pick button")
    shot(pg, "choose")
    pg.click("#pick button:has-text('Manager')")
    pg.wait_for_selector("#empty")
    shot(pg, "empty")
    pg.fill("#text", "How is <b>the shop</b>?")
    pg.click("#send")
    pg.wait_for_function("!document.querySelector('.going')")
    assert sent() == [(f"cs-{A}", "How is <b>the shop</b>?")]
    # the terminal records it: still one message, then the answer
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 1))
    transcript(home, U1, [rec("user", "How is <b>the shop</b>?", t=now, turnOrigin="human"),
                          rec("assistant", "Open. <img src=x onerror=alert(1)>", t=now)])
    pg.wait_for_selector(".them")
    assert pg.locator(".me").count() == 1 and pg.locator("#feed img, .me b").count() == 0
    # a half-written answer survives an update; a tap answers the asker
    q = asks.create(home / "state.json", "Raise prices?", B, "«Shop» · " + B)
    pg.fill(".own input", "only the la")
    talk_log.add(A, "One more thing")
    pg.wait_for_selector("text=One more thing")
    assert pg.input_value(".own input") == "only the la"
    pg.click(".opt:has-text('Yes')")
    pg.wait_for_selector("text=Your answer:")
    assert sent()[-1][0] == f"cs-{B}" and asks.get(home / "state.json", q["id"])["answer"] == "Yes"
    # not delivered: the words come back, with the reason
    terms.shells.add(A)
    pg.fill("#text", "And the photos?")
    pg.click("#send")
    pg.wait_for_selector("#fail:not([hidden])")
    assert pg.input_value("#text") == "And the photos?" and "shell" in pg.inner_text("#fail")
    shot(pg, "not-sent")
    pg.close()


@pytest.mark.parametrize("width", [1440, 390, 320])
def test_the_panel_opens_it(browser, panel, width):   # noqa: F811
    """The button in the panel's top bar: seen on every width, also over a terminal; it cuts nothing."""
    ctx, pg = _open(browser, panel, FakeAPI(), width=width, height=844, mobile=width < 700)
    over = "document.querySelector('.topbar').scrollWidth - document.querySelector('.topbar').clientWidth"
    assert pg.is_visible("#chatBtn") and pg.evaluate(over) <= 1
    shot(pg, f"panel-{width}")
    if width < 700:                               # a phone: a page of its own, the whole screen
        pg.route(re.compile("/tasks/chat"), lambda r: r.fulfill(status=200, content_type="text/html", body="chat"))
        pg.click("#list .card[data-sid] .proj")
        pg.wait_for_selector("#wrap iframe")
        assert pg.is_visible("#chatBtn") and pg.evaluate(over) <= 1
        pg.click("#chatBtn")
        pg.wait_for_url("**/tasks/chat")
        return ctx.close()
    pg.click("#chatBtn")
    pg.wait_for_selector("#wrap iframe")
    assert pg.get_attribute("#wrap iframe", "src") == "/tasks/chat"
    assert pg.is_visible("#chatBtn") and pg.evaluate(over) <= 1
    pg.click("#list .card[data-sid] .proj")
    pg.wait_for_function("document.querySelector('#wrap iframe').src.includes('/sess/')")
    assert pg.is_visible("#chatBtn") and pg.evaluate(over) <= 1
    ctx.close()
