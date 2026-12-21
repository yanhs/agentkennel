"""A terminal that finishes loading takes the keyboard — but not from where the user has
since put it (web/js/viewer.js openFrame).

The bug (21.12.2026): the iframe's `load` focused the terminal unconditionally. Open a
terminal, press ⋯ and arrow through the menu before ttyd has loaded: the late load pulled
focus into the iframe and the menu closed under the keyboard (test_account_menu_keyboard
failed on busy runners for this reason).

The /sess/ page is held until the test releases it, so the load comes exactly when wanted.
"""
import re

from tests.test_index_lib import _open, api, browser, row, site  # noqa: F401

STUB = "<html><body style='background:#000;color:#0f0'>ttyd stub</body></html>"


def _hold_terminal(pg):
    """The next /sess/ request waits until release() (newer routes win over _open's stub)."""
    held = []
    pg.route(re.compile(r"/sess/"), lambda r: held.append(r))

    def release():
        for _ in range(200):                       # the request reaches Python during a call
            if held:
                break
            pg.wait_for_timeout(25)
        assert held, "the terminal page was never requested"
        pg.evaluate("""() => { window.__frameLoaded = false;
            document.querySelector('#wrap iframe').addEventListener('load',
                () => { window.__frameLoaded = true; }); }""")
        held.pop(0).fulfill(status=200, content_type="text/html", body=STUB)
        pg.wait_for_function("window.__frameLoaded === true")   # the page's own handler ran first
    return release


def _active(pg):
    return pg.evaluate("document.activeElement && (document.activeElement.id || document.activeElement.tagName)")


def test_a_loaded_terminal_takes_the_keyboard(browser, site, api):  # noqa: F811
    ctx, pg = _open(browser, site, api)
    try:
        release = _hold_terminal(pg)
        pg.click(row("dddd0004") + " .proj")
        release()
        assert _active(pg) == "IFRAME"
    finally:
        ctx.close()


def test_a_late_load_keeps_the_keyboard_in_the_open_menu(browser, site, api):  # noqa: F811
    ctx, pg = _open(browser, site, api)
    try:
        release = _hold_terminal(pg)
        pg.click(row("dddd0004") + " .proj")
        pg.focus("#tMenu")
        pg.keyboard.press("Enter")
        first = _active(pg)
        assert first == pg.evaluate("document.querySelector('#tMenuList [role=menuitem]').id")
        release()                                  # the terminal loads while the menu is open
        assert pg.evaluate("!document.getElementById('tMenuList').hidden"), "the menu closed"
        assert _active(pg) == first
        pg.keyboard.press("ArrowDown")
        assert _active(pg) not in (first, "IFRAME", "BODY")
    finally:
        ctx.close()
