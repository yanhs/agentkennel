"""The board page and the archive (owner 17.12.2026): done tasks older than a week are not sent
with the board; the page shows them under Done on request and finds them by search."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tasks_board_next import Board, browser  # noqa: F401  (the browser fixture)


def iso(days=0, minutes=0):
    return (datetime.now(timezone.utc) - timedelta(days=days, minutes=minutes)).isoformat(timespec="seconds")


def t(tid, status, days, minutes=0):
    return {"id": tid, "title": f"Job {tid}", "agent": "claude · acme", "status": status,
            "created": iso(days + 1), "updated": iso(days, minutes),
            "items": [{"title": "only step", "status": "done", "note": "", "updated": iso(days)}]}


class PostBoard(Board):
    def __init__(self, path):
        super().__init__(path)
        H = self.httpd.RequestHandlerClass

        class Prefixed(H):
            def do_POST(self):
                if self.path.startswith("/tasks"):
                    self.path = self.path[len("/tasks"):] or "/"
                return super().do_POST()
        self.httpd.RequestHandlerClass = Prefixed


@pytest.fixture
def board(tmp_path):
    b = PostBoard(tmp_path / "state.json")
    b.write({"title": "T", "tasks": [t("open-1", "active", 0), t("open-2", "active", 1),
                                     t("fresh-done", "done", 1), t("fresh-done-2", "done", 2)]})
    (tmp_path / "state-archive.json").write_text(json.dumps(
        {"tasks": [t(f"arch-{i:03d}", "done", 10, minutes=i) for i in range(60)]}))
    yield b
    b.close()


@pytest.fixture
def page(browser, board):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(board.url)
    pg.wait_for_selector(".task")
    yield pg
    ctx.close()
    assert not errors, errors


def done_ids(pg):
    return pg.eval_on_selector_all('section.group[data-group="done"] .task', "els => els.map(e => e.dataset.id)")


def test_the_archive_is_not_loaded_until_asked_and_then_comes_50_at_a_time(page):
    assert "60 archived" in page.inner_text("#summary")
    page.click('section.group[data-group="done"] .group-head')
    assert sorted(done_ids(page)) == ["fresh-done", "fresh-done-2"]
    more = page.locator("button.arch-more")
    assert "60 older" in more.inner_text()
    more.click()
    page.wait_for_function("document.querySelectorAll('section.group[data-group=\"done\"] .task').length >= 52")
    assert len(done_ids(page)) == 52 and "arch-000" in done_ids(page)
    page.click("button.arch-more")
    page.wait_for_function("document.querySelectorAll('section.group[data-group=\"done\"] .task').length >= 62")
    assert page.locator("button.arch-more").count() == 0


def test_search_finds_an_archived_task_without_opening_the_archive(page):
    page.fill("#q", "arch-047")
    page.wait_for_selector('.task[data-id="arch-047"]')
    assert done_ids(page) == ["arch-047"]


def test_archive_done_moves_the_fresh_done_tasks_off_the_board(page, board):
    page.on("dialog", lambda d: d.accept())
    page.click('section.group[data-group="done"] .group-head')
    page.click("section.group[data-group=done] .arch-now")
    page.wait_for_function("document.querySelector('#summary').innerText.includes('62 archived')")
    state = json.loads(board.state_path.read_text())
    assert sorted(x["id"] for x in state["tasks"]) == ["open-1", "open-2"]


def test_with_every_done_task_archived_the_done_section_still_offers_the_archive(page, board):
    board.write({"title": "T", "tasks": [t("open-1", "active", 0)]})
    page.wait_for_function("!document.querySelector('.task[data-id=\"fresh-done\"]')")
    sec = page.locator('section.group[data-group="done"]')
    assert sec.is_visible()
    sec.locator(".group-head").click()
    assert page.locator("button.arch-more").is_visible()


def test_the_archive_has_its_own_button_next_to_done_that_works_on_a_phone(browser, board):  # noqa: F811
    """17.12.2026 the owner: "I don't see where to look at the archive" - "Show archive" sat
    inside the collapsed Done section and the header count is hidden on a phone."""
    for width in (1280, 390):
        ctx = browser.new_context(viewport={"width": width, "height": 800})
        pg = ctx.new_page()
        pg.goto(board.url)
        pg.wait_for_selector(".task")
        btn = pg.locator('#status-filter [data-status="archive"]')
        assert btn.is_visible() and btn.locator(".n").inner_text() == "60"
        btn.click()
        pg.wait_for_selector('.task[data-id="arch-000"]')
        assert pg.locator('.task[data-id="arch-000"]').is_visible()
        assert btn.get_attribute("aria-pressed") == "true"
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        ctx.close()


def test_the_done_section_offers_to_archive_its_tasks(page):
    page.click('section.group[data-group="done"] .group-head')
    assert page.locator("section.group[data-group=done] .arch-now").is_visible()


def test_the_header_has_no_archive_button(page):
    """17.12.2026 the owner: "Archive done" in the header was unclear; it lives in Done."""
    assert page.locator("#summary .arch-now").count() == 0
