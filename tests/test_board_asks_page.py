"""The board's "For you" section, driven in Chromium against the real server.py.

Shared checks, not remembered decisions: nothing in the section overlaps, nothing scrolls
sideways (1440, 390, 320), every text fits its box, the open count is visible in the header
on a phone, an empty section takes no space, and what the owner is typing survives a live
update. Plus the flows: a quick button answers and the answer is typed into the asker; an
undelivered answer stays with its reason and Retry sends it.

Screenshots (1440 and 390, three open questions, one undelivered, one answered) go to
$ASKS_SHOTS when it is set."""
from __future__ import annotations

import importlib
import json
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "tasks-dashboard"
for p in (str(TASKS), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import asks            # noqa: E402
from tests.test_board_asks import A, B, Terms   # noqa: E402

C = "cccc3333"
LONG = "https://agents.example.com/" + "verylongunbrokensegment" * 6
TASKS_STATE = {"title": "T", "tasks": [
    {"id": "mb-pricing", "title": "SiteMaker: new prices", "agent": "claude · sitemaker",
     "status": "active", "created": "2026-12-21T08:00:00+00:00",
     "updated": "2026-12-21T09:00:00+00:00", "items": []}]}


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--font-render-hinting=none"])
        yield br
        br.close()


@pytest.fixture
def board(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text(json.dumps(TASKS_STATE))
    monkeypatch.setenv("TRACKER_STATE", str(state))
    sys.modules.pop("server", None)
    srv = importlib.import_module("server")

    class Prefixed(srv.H):          # like the proxy: /tasks/... -> /...
        def _strip(self):
            if self.path.startswith("/tasks"):
                self.path = self.path[len("/tasks"):] or "/"

        def do_GET(self):
            self._strip()
            return super().do_GET()

        def do_POST(self):
            self._strip()
            return super().do_POST()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Prefixed)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield state, f"http://127.0.0.1:{httpd.server_address[1]}/tasks/"
    httpd.shutdown()


@pytest.fixture
def terms(monkeypatch):
    return Terms(monkeypatch)


def fill(state, terms):
    """Three open questions (one long, one errand), one undelivered, one answered."""
    q1 = asks.create(state, "Ship the new prices ($99 a month, $750 + $29) to every customer "
                            "today, or wait for Monday?", aid=A, label=f"«CEO» · {A}",
                     task="mb-pricing")
    q2 = asks.create(state, "Pick up the registered letter at the post office and send me a "
                            "photo of the first page.", aid=B, label=f"«Shop» · {B}",
                     kind="errand")
    q3 = asks.create(state, "Which domain for the new client: " + LONG, aid=C,
                     label="«" + "a very long terminal name " * 3 + f"» · {C}",
                     options=["the .com", "the .net", "ask the client"])
    q4 = asks.create(state, "Restart the mail worker now?", aid=B, label=f"«Shop» · {B}")
    q5 = asks.create(state, "Is the logo fine on dark?", aid=A, label=f"«CEO» · {A}")
    terms.shells.add(B)
    asks.answer(state, q4["id"], "yes, now")            # -> undelivered (a shell)
    terms.shells.clear()
    asks.answer(state, q5["id"], "Yes")                 # -> answered
    terms.log.clear()
    return q1, q2, q3, q4, q5


def open_page(browser, url, width, height=900):
    ctx = browser.new_context(viewport={"width": width, "height": height}, color_scheme="light")
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(url)
    pg.wait_for_selector(".task")
    return ctx, pg, errors


def shot(pg, name):
    d = os.environ.get("ASKS_SHOTS")
    if d:
        Path(d).mkdir(parents=True, exist_ok=True)
        pg.evaluate("window.scrollTo(0, 0)")
        pg.wait_for_timeout(100)
        pg.screenshot(path=str(Path(d) / name), full_page=True)


INVARIANTS = """() => {
  const sec = document.querySelector('#asks');
  const doc = document.documentElement;
  const out = { sideways: doc.scrollWidth - doc.clientWidth, overlaps: [], cut: [] };
  const boxes = [...sec.querySelectorAll('.ask')].map(e => e.getBoundingClientRect());
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j];
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
      out.overlaps.push([i, j]);
  }
  // inside a card: siblings in one row must not overlap either
  sec.querySelectorAll('.ask *').forEach(el => {
    if (!el.offsetParent || el.children.length) return;
    if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflow !== 'visible')
      out.cut.push(el.className + ': ' + el.textContent.slice(0, 40));
    const r = el.getBoundingClientRect(), s = sec.getBoundingClientRect();
    if (r.width && (r.right > s.right + 1 || r.left < s.left - 1))
      out.cut.push('outside: ' + el.className + ': ' + el.textContent.slice(0, 40));
  });
  const ctrls = [...sec.querySelectorAll('.ask button, .ask input')].filter(e => e.offsetParent)
    .map(e => e.getBoundingClientRect());
  for (let i = 0; i < ctrls.length; i++) for (let j = i + 1; j < ctrls.length; j++) {
    const a = ctrls[i], b = ctrls[j];
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
      out.overlaps.push(['ctrl', i, j]);
  }
  return out;
}"""


@pytest.mark.parametrize("width", [1440, 390, 320])
def test_the_section_holds_together_at_every_width(browser, board, terms, width):
    state, url = board
    fill(state, terms)
    ctx, pg, errors = open_page(browser, url, width)
    pg.wait_for_selector("#asks .ask")
    pg.click("#asks .ask-history summary")            # the history open too
    pg.wait_for_timeout(200)
    res = pg.evaluate(INVARIANTS)
    assert res["sideways"] <= 1, res
    assert res["overlaps"] == [], res
    assert res["cut"] == [], res
    # above the tasks
    y_asks = pg.locator("#asks").bounding_box()["y"]
    y_act = pg.locator('section.group[data-group="active"]').bounding_box()["y"]
    assert y_asks < y_act
    # the open count, in the header, on screen
    pill = pg.locator("#asks-pill")
    assert pill.is_visible()
    box = pill.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    assert "4" in pill.inner_text()                     # 3 open + 1 undelivered wait for him
    if width != 320:
        shot(pg, f"asks-{width}.png")
    ctx.close()
    assert not errors, errors


def test_an_empty_section_takes_no_space(browser, board):
    _, url = board
    ctx, pg, errors = open_page(browser, url, 1440)
    pg.wait_for_timeout(300)
    sec = pg.locator("#asks")
    assert not sec.is_visible()
    assert not pg.locator("#asks-pill").is_visible()
    ctx.close()
    assert not errors, errors


def test_a_quick_button_answers_and_the_asker_gets_it(browser, board, terms):
    state, url = board
    q1, *_ = fill(state, terms)
    ctx, pg, errors = open_page(browser, url, 1440)
    card = pg.locator(f'#asks .ask[data-id="{q1["id"]}"]')
    card.locator("button.ask-opt").first.click()
    pg.wait_for_function(f"""() => !document.querySelector('#asks .ask-list .ask[data-id="{q1["id"]}"]')""",
                         timeout=10000)
    typed = terms.typed()
    assert [s for s, _ in typed] == [f"cs-{A}"] and q1["id"] in typed[0][1]
    assert asks.get(state, q1["id"])["status"] == "answered"
    pg.click("#asks .ask-history summary")
    assert pg.locator(f'#asks .ask-history [data-id="{q1["id"]}"]').is_visible()
    ctx.close()
    assert not errors, errors


def test_a_typed_answer_survives_a_live_update_and_is_sent(browser, board, terms):
    state, url = board
    q1, q2, *_ = fill(state, terms)
    ctx, pg, errors = open_page(browser, url, 1440)
    field = pg.locator(f'#asks .ask[data-id="{q2["id"]}"] input.ask-input')
    field.fill("on my way, ")
    asks.create(state, "One more thing?", aid=A, label=f"«CEO» · {A}")   # a live update
    pg.wait_for_function("() => document.querySelectorAll('#asks .ask-list .ask').length === 5",
                         timeout=10000)
    assert field.input_value() == "on my way, "
    field.press("End")
    field.type("done by 5")
    field.press("Enter")
    pg.wait_for_function(f"""() => !document.querySelector('#asks .ask-list .ask[data-id="{q2["id"]}"]')""",
                         timeout=10000)
    assert asks.get(state, q2["id"])["answer"] == "on my way, done by 5"
    ctx.close()
    assert not errors, errors


def test_undelivered_shows_why_and_retry_sends_it(browser, board, terms):
    state, url = board
    *_, q4, _ = fill(state, terms)
    ctx, pg, errors = open_page(browser, url, 390)
    card = pg.locator(f'#asks .ask[data-id="{q4["id"]}"]')
    assert "not Claude" in card.inner_text()
    assert "yes, now" in card.inner_text()                       # the answer is kept
    card.locator("button.ask-retry").click()
    pg.wait_for_function(f"""() => !document.querySelector('#asks .ask-list .ask[data-id="{q4["id"]}"]')""",
                         timeout=10000)
    assert [s for s, _ in terms.typed()] == [f"cs-{B}"]
    ctx.close()
    assert not errors, errors


def test_both_board_pages_link_the_section():
    a = (TASKS / "static" / "index.html").read_text()
    b = (TASKS / "static" / "index-next.html").read_text()
    assert a == b
    assert 'src="asks.js"' in a and 'href="asks.css"' in a
