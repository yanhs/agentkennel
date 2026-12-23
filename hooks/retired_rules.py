"""Blocks earlier versions wrote into the CLAUDE.md of their own, word for word.

v2.0.2 to v2.9.0 also told every agent how its author likes tests, links, websites and file
sizes. Those are a house's habits, not the product's rules: an update takes them out again.
Only the exact text is taken: a block a person edited is theirs.
"""
from claude_md import SAFETY_MARK, SAFETY_MD

OLD_TDD_MD = """\
{mark}
## Test first
Every code change starts with a test that fails for the right reason, then the code
that makes it pass, then the whole test suite, and the result is shown before you say
"done". A bug fix starts with a test that reproduces the bug. If your change breaks an
existing test, fix the change, not the test. Skip only for docs, config values and
one-off commands.
"""
TDD_MD = """\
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
DEV_MD = """\
{mark}
## Dev first, checks after
Where there is a dev copy, an asked-for change is on it in a minute or two. A small one (a
word, a line, an order, one component): make it yourself, commit those files by name, push,
say it is on dev - no helper agent, no test cycle first. A big one (new screens, a data
model): a helper may work in its own copy and merges when it builds and looks right. The
affected tests run after, in the background and in parallel; red is fixed by the next
commit. The full test set is the gate before live, never before dev.
"""
LINKS_MD = """\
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
OLD_SAFETY_MD = """\
{mark}
## Safety: what never happens without the person
- Secrets and personal data (keys, tokens, passwords, IP addresses, phone numbers, user ids)
  never go into a commit, a public file or a link. Add files by name (never `git add -A` or
  `git add .`), read the diff before a push, use made-up values in tests.
- Signals only to processes you started: kill the PID you saved. Never `pkill -f` or
  `killall` by name: a pattern can match the terminals' tmux server and close them all.
- Ask first: deleting what you did not create, force-push or rewriting pushed history,
  dropping data, anything sent to other people (mail, messages, posts). A yes covers that
  one action only.
- Don't print environment variables or config files that hold secrets: name the key only.
- A job that runs later without you (timer, cron, scheduled send) reports its result to
  the person, success and failure alike.
- Try risky changes on a copy, never on the live system. "Done" means you checked the
  result, not that the command finished.
"""

_TDD, _DEV, _LINKS, _WEB, _FILES = (f"<!-- agentkennel-{n} -->" for n in
                                    ("tdd", "dev-first", "links", "web", "small-files"))
# (mark, the text it had, what stands there now)
REPLACED = ((SAFETY_MARK, OLD_SAFETY_MD, SAFETY_MD),
            (_TDD, OLD_TDD_MD, ""), (_TDD, TDD_MD, ""), (_DEV, DEV_MD, ""),
            (_LINKS, OLD_LINKS_MD, ""), (_LINKS, LINKS_MD, ""),
            (_WEB, OLD_WEB_MD, ""), (_WEB, WEB_MD, ""), (_FILES, FILES_MD, ""))


def refreshed(text: str) -> str:
    for mark, was, now in REPLACED:
        for m in (mark, mark.replace("<!-- agentkennel-", "<!-- agentdeck-", 1)):
            old = was.format(mark=m)
            if not now:
                text = text.replace("\n" + old, "")      # with the blank line above it
            text = text.replace(old, now.format(mark=m))
    return text
