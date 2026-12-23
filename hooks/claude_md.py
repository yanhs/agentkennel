"""What AgentKennel writes into ~/.claude/CLAUDE.md: what its agents need to work with it
safely, and three working habits under a heading of their own. The README ("What is written
into your CLAUDE.md") lists every block; a test compares.
"""
CLAUDE_MD = """\
# Working rules (AgentKennel)
For AgentKennel's own terminals (AGENTKENNEL_SESSION is set there). In any other Claude Code
session leave the AgentKennel sections of this file aside.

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

# What the agents must know about where they run. 27.10.2026 a sandbox agent, asked
# whether changing the password and opening the web would stop the first terminal,
# answered "I can't tell how your platform works". Every fact below is AgentKennel's.
ENV_MARK = "<!-- agentkennel-environment -->"
ENV_MD = """\
{mark}
## Where you run: an AgentKennel terminal
The dashboard and the Telegram bot are two windows into the same terminals: closing
them, logging in elsewhere or changing the password stops nothing. A terminal is one
conversation; restart or reopening after an idle unload resumes it (claude --resume).
A new terminal is a new conversation and sees no other: keep shared facts in files or memory.
"""
# The first line of the CLAUDE.md we write: how a file of ours is told from a person's
# own. The product was called AgentDeck until 29.10.2026; files written then keep that
# header and still get the newer blocks.
OWN_HEADERS = ("# Working rules (AgentKennel)", "# Working rules (AgentDeck)")

# What never happens without the person. The guard hooks (guard_secrets, guard_kill,
# guard_email) hold the same lines in code.
SAFETY_MARK = "<!-- agentkennel-safety -->"
SAFETY_MD = """\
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
# Working habits: not safety, not needed by the product. They stand under their own heading, the
# README says so and how to remove them (the owner asked for them in the release: 28.10, 02.11, 09.12).
TDD_MARK = "<!-- agentkennel-tdd -->"
DEV_MARK = "<!-- agentkennel-dev-first -->"
LINKS_MARK = "<!-- agentkennel-links -->"
TDD_MD = """\
{mark}
## Working habits: what to test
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
## Working habits: dev first, checks after
Where there is a dev copy, an asked-for change is on it in a minute or two. A small one (a
word, a line, an order, one component): make it yourself, commit those files by name, push,
say it is on dev - no helper agent, no test cycle first. A big one (new screens, a data
model): a helper may work in its own copy and merges when it builds and looks right. The
affected tests run after, in the background and in parallel; red is fixed by the next
commit. The full test set is the gate before live, never before dev.
"""
LINKS_MD = """\
{mark}
## Working habits: links
Nothing touches a link: right after the address comes a space or a line break, never a
period, comma, bracket or quote, and no [text](url) form (chat apps and terminals glue the
next character to the address and the link stops opening). Put a link where it is needed,
in the sentence or the step it belongs to.
"""
# Blocks of the CLAUDE.md that AgentKennel wrote itself, once each.
# Keeping only a block's mark line opts out of it: the block is not added back.
OWN_BLOCKS = ((ENV_MARK, ENV_MD), (SAFETY_MARK, SAFETY_MD), (TDD_MARK, TDD_MD),
              (DEV_MARK, DEV_MD), (LINKS_MARK, LINKS_MD))

SERVICES_MARK = "<!-- agentkennel-services -->"
SERVICES_MD = """\
{mark}
## Programs that must keep running: make them services
An AgentKennel terminal is unloaded when idle and what it started dies with it (&, nohup, tmux).
A tunnel, a site's server, a bot: put its command in {dir}/<name>.sh
(name: a-z 0-9 - _), in the foreground (`exec <program>`, no &, no daemon mode).
The keeper starts it in seconds, restarts it if it crashes, logs to <name>.log.
State: `curl -s localhost:9876/status`; `curl -X POST localhost:9876/stop/<name>`
(also start, restart). Delete the file to remove it. At most 10 services.
When you add, stop or remove a service, tell the user in one line what and why.
"""


def has_mark(text: str, mark: str) -> bool:
    """The block's mark is in the file, under its name or its name before v2.1.0
    (compat: <!-- agentdeck-... --> in a CLAUDE.md the earlier version wrote)."""
    return mark in text or mark.replace("<!-- agentkennel-", "<!-- agentdeck-", 1) in text
