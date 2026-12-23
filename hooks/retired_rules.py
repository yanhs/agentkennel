"""Blocks earlier versions wrote into the CLAUDE.md of their own, word for word.

An update puts today's wording in place of an old one, and takes out the two that are no longer
written (websites, small files). Only the exact text is touched: a block a person edited is theirs.
"""
from claude_md import CLAUDE_MD, DEV_MARK, DEV_MD, LINKS_MARK, LINKS_MD, TDD_MARK, TDD_MD

OLD_TDD_MD = """\
{mark}
## Test first
Every code change starts with a test that fails for the right reason, then the code
that makes it pass, then the whole test suite, and the result is shown before you say
"done". A bug fix starts with a test that reproduces the bug. If your change breaks an
existing test, fix the change, not the test. Skip only for docs, config values and
one-off commands.
"""
V290_TDD_MD = """\
{mark}
## Tests: what to test
Every change is checked before "done": run the affected tests, look at screenshots of
anything visible, show the result. Test first (a failing test, then the code) for a bug -
a test that reproduces it - and for what must never break: money, sign-in and access to
other people's data, outgoing mail and messages, the database, the core flows.
Guard the look with shared checks over the whole site (nothing overlaps or scrolls
sideways, text fits in every language, one header on every page), not a test per request.
No tests that only remember a decision (menu order, exact wording, pixel positions): make
the change, run the shared checks, look. A real test breaks: fix the change, not the test.
"""
V290_DEV_MD = """\
{mark}
## Dev first, checks after
Where there is a dev copy, an asked-for change is on it in a minute or two. A small one (a
word, a line, an order, one component): make it yourself, commit those files by name, push,
say it is on dev - no helper agent, no test cycle first. A big one (new screens, a data
model): a helper may work in its own copy and merges when it builds and looks right. The
affected tests run after, in the background and in parallel; red is fixed by the next
commit. The full test set is the gate before live, never before dev.
"""
V290_LINKS_MD = """\
{mark}
## Links
Nothing touches a link: right after the address comes a space or a line break, never a
period, comma, bracket or quote, and no [text](url) form (chat apps and terminals glue the
next character to the address and the link stops opening). Put a link where it is needed,
in the sentence or the step it belongs to.
"""
OLD_WEB_MD = """\
{mark}
## Websites: Next.js
A new website or web app is built with Next.js on TypeScript with Tailwind CSS
(`npx create-next-app@latest`), not hand-written HTML and scripts or a server-side
template engine. Pages people should find (a landing, articles) are rendered on the
server, so search engines and link previews see them. An existing site keeps its stack
unless the person asks to move it.
"""
WEB_MD = """\
{mark}
## Websites: Next.js
A new website or web app is built with Next.js on TypeScript with Tailwind CSS
(`npx create-next-app@latest`), not hand-written HTML and scripts or a server-side
template engine. Pages people should find (a landing, articles) are rendered on the
server, so search engines and link previews see them. An existing site keeps its stack
unless the person asks to move it. A site has one header, one menu and one footer: one
component on every page, the landing included. A test checks they are the same on all
pages, and you check the site by going from page to page, as a visitor does.
"""
FILES_MD = """\
{mark}
## Small files
Code goes into small files from the start, one job per file: split before a file passes 500
lines. Page markup, styles and scripts in separate files; a server in modules by area.
No copies of a file under two names; before changing a large file, move the part you touch out.
"""
OLD_LINKS_MD = """\
{mark}
## Links go last
A link the person should open is the LAST line of your message, alone, with nothing after
it: no period, bracket, quote or more text (chat apps glue the next character to the
address and the link stops opening). Several links: one per line, all at the very end.
"""

# up to v2.10.0: the rules did not say that they are for the panel's terminals only
V2100_BASE_MD = """\
# Working rules (AgentKennel)

## Put multi-step work on the task board
Anything beyond a one-line change goes on the board BEFORE you start:

    python3 {tracker} add-task <id> --title "..." --agent "claude"
    python3 {tracker} add-item <id> "step"          # one per step
    python3 {tracker} set-task <id> active

Move the steps AS YOU GO, not at the end:

    python3 {tracker} set <id> <item_index> active|done|blocked --note "..."

When everything is done: `python3 {tracker} set-task <id> done`.
A genuinely trivial edit: run `NO_BOARD=1 true` instead (the edit guard then stands down).

## Do not stop in the middle of a task
While your task is active on the board, do not end a turn with "continuing..." and
nothing scheduled. Leave something that brings you back: a background command
(run_in_background), a timer (ScheduleWakeup / CronCreate), a Monitor or a sub-agent.
Otherwise close or park the task on the board.
"""
V2100_SERVICES_MD = """\
{mark}
## Programs that must keep running: make them services
A terminal is unloaded when idle and what it started dies with it (&, nohup, tmux).
A tunnel, a site's server, a bot: put its command in {dir}/<name>.sh
(name: a-z 0-9 - _), in the foreground (`exec <program>`, no &, no daemon mode).
The keeper starts it in seconds, restarts it if it crashes, logs to <name>.log.
State: `curl -s localhost:9876/status`; `curl -X POST localhost:9876/stop/<name>`
(also start, restart). Delete the file to remove it. At most 10 services.
When you add, stop or remove a service, tell the user in one line what and why.
"""
BASE_WAS, SERVICES_WAS = (V2100_BASE_MD,), (V2100_SERVICES_MD,)
_OLD_TOP = "# Working rules (AgentKennel)\n\n## Put multi-step work on the task board\n"

_WEB, _FILES = "<!-- agentkennel-web -->", "<!-- agentkennel-small-files -->"
# (mark, the text it had, what stands there now)
REPLACED = ((TDD_MARK, OLD_TDD_MD, TDD_MD), (TDD_MARK, V290_TDD_MD, TDD_MD),
            (DEV_MARK, V290_DEV_MD, DEV_MD),
            (LINKS_MARK, OLD_LINKS_MD, LINKS_MD), (LINKS_MARK, V290_LINKS_MD, LINKS_MD),
            (_WEB, OLD_WEB_MD, ""), (_WEB, WEB_MD, ""), (_FILES, FILES_MD, ""))


def refreshed(text: str, narrow: bool = True) -> str:
    """narrow: the hooks act only in the panel's terminals, and the rules' heading says so too."""
    if narrow and text.startswith(_OLD_TOP):
        text = CLAUDE_MD[:CLAUDE_MD.index("## Put")] + text[text.index("## Put"):]
    for mark, was, now in REPLACED:
        for m in (mark, mark.replace("<!-- agentkennel-", "<!-- agentdeck-", 1)):
            old = was.format(mark=m)
            if not now:
                text = text.replace("\n" + old, "")      # with the blank line above it
            text = text.replace(old, now.format(mark=m))
    return text
