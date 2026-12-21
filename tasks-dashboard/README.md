# tasks-dashboard

Live, shared task board for all Claude agents on this server. One `state.json`, pushed to
every open tab over SSE (plus a 5s baseline poll, robust behind a CDN).

- **URL:** https://agents.example.com/tasks/ (behind the same cookie auth as the launcher)
- **Backend:** `server.py` on `127.0.0.1:9308` (stdlib HTTP + SSE). User systemd unit
  `tasks-tracker.service` (`~/.config/systemd/user/`), `Restart=always`, linger on.
- **nginx:** `location /tasks/` in `/etc/nginx/sites-available/agents-subdomain`
  → `proxy_pass http://127.0.0.1:9308/` with `proxy_buffering off` for SSE.
- **UI:** `static/index.html` (auto-updating; follows the system light/dark theme). Search
  across tasks, steps and notes; status filters (All / Active / Blocked / Pending / Done);
  an agent filter; sort by recently updated, recently created or title; created/updated
  dates and times. The dashboard's **T** button opens it as a tab. The previous page is kept
  as `static/index-old.html`.

## Move the board (any agent)

    python3 tracker.py add-task <id> --title "..." --agent <name>
    python3 tracker.py add-item <id> "step title"
    python3 tracker.py set <id> <item_index> <todo|active|done|blocked> [--note "..."]
    python3 tracker.py set-task <id> <active|done|paused>
    python3 tracker.py show

Writes are atomic (temp file + rename) so the SSE server never reads a half-written state.

Run inside Claude Code, every command that changes a task also records the agent's **session code** on the task
(the first 8 characters of `CLAUDE_CODE_SESSION_ID` — the same code the dashboard's terminal
list shows). `add-task` takes the task over with the new code; later commands only fill a
missing one.

## Ask the owner: the "For you" section

    python3 tracker.py ask "<text>" [--kind decision|errand] [--options "yes|no"] [--task <id>] [--from <terminal id>] [--tg]
    python3 tracker.py asks                     # open and answered questions
    python3 tracker.py ask-close <id> [--note "..."]   # withdraw it

A question is its own record in `asks.json` next to `state.json` (`asks.py`). The board shows
the open ones above the tasks, with quick answers (the options; Yes / No for a decision, Done
for an errand) and a text field. The owner's answer is typed into the asking terminal as one
line, `Owner's answer to question <id> «<its start>»: <answer>` (`asks_deliver.py`: loads an
unloaded terminal first, types only into Claude, never interrupts). Not delivered: the question
stays with the reason and a Retry button. The asking terminal is the one the command runs in;
outside a terminal, `--from` names it. `--tg` also sends it to the owner in Telegram; his reply
there goes to the same terminal and marks the question answered.

## Auto-sync a long/background job to the board

    ./track-run.sh <task_id> <item_index> [--note "..."] -- <command...>

Wraps a command so it reports its own status: item → `active` on start, `done` on exit 0,
`blocked` (note `exit N`) on failure. The command's exit code is preserved and tracker
errors never break it. Use this for background jobs so the board can't go stale — no manual
`set` afterwards. Example:

    ./track-run.sh pipeline-quality 7 --note "e2e validation" -- \
      docker exec my-app python3 run_eval.py --input data/sample.pdf ...
