"""What AgentKennel writes into ~/.claude/CLAUDE.md: only what its agents need to work with it
safely. The README ("What is written into your CLAUDE.md") lists every block; a test compares.
How to write code, tests or websites is the person's business, not ours.
"""
CLAUDE_MD = """\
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
"""
# Blocks of the CLAUDE.md that AgentKennel wrote itself, once each.
# Keeping only a block's mark line opts out of it: the block is not added back.
OWN_BLOCKS = ((ENV_MARK, ENV_MD), (SAFETY_MARK, SAFETY_MD))

SERVICES_MARK = "<!-- agentkennel-services -->"
SERVICES_MD = """\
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


def has_mark(text: str, mark: str) -> bool:
    """The block's mark is in the file, under its name or its name before v2.1.0
    (compat: <!-- agentdeck-... --> in a CLAUDE.md the earlier version wrote)."""
    return mark in text or mark.replace("<!-- agentkennel-", "<!-- agentdeck-", 1) in text
