"""What a guest installed is never lost: a sandbox made anew starts from a snapshot of the old
one (apt, npm -g, pip, anything outside its disk), not from the clean image.

    guestctl recreate NAME                 the same system, new settings
    guestctl recreate NAME --image NEW     its own system with NEW's AgentKennel put in
    guestctl recreate NAME --fresh         the clean image: what was installed is gone

The snapshot (agentkennel-guest-own:<name>-<time>) stays in the guest's Docker; the one before it
goes after the new sandbox runs. The guest's pass and password are blanked in it."""
from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Callable

import where

SECRETS = ("ANTHROPIC_AUTH_TOKEN", "AGENTKENNEL_PASSWORD", "AGENTDECK_PASSWORD")
MAX_LAYERS = 110                      # Docker's own end is 127
# The guest's own sh, find and tar run here: without a network (put_in), for a build is outside the
# sandboxes' firewall. One step, so the old AgentKennel doesn't stay underneath: the program, its tools, Claude Code
# and the Telegram library from the new image; the guest's own system around them stays.
_PUT_IN = r"""RUN --mount=type=bind,from=%s,target=/new set -e; \
  find /app -mindepth 1 -maxdepth 1 ! -name .sessions -exec rm -rf {} +; \
  tar -C /new/app --exclude=./.sessions -cf - . | tar -C /app -xf -; \
  cp -af /new/usr/local/bin/ttyd /new/usr/local/bin/caddy /new/usr/local/bin/claude /usr/local/bin/; \
  rm -rf /usr/local/lib/node_modules/@anthropic-ai/claude-code; mkdir -p /usr/local/lib/node_modules/@anthropic-ai; \
  cp -a /new/usr/local/lib/node_modules/@anthropic-ai/claude-code /usr/local/lib/node_modules/@anthropic-ai/; \
  for d in /new/usr/local/lib/python3*/dist-packages; do t="${d#/new}"; [ ! -d "$t" ] || { \
    rm -rf "$t"/telegram "$t"/python_telegram_bot-*; cp -a "$d"/telegram "$d"/python_telegram_bot-* "$t"/; }; done; \
  mkdir -p /etc/claude-code
"""


def _run(words, **kw):
    return subprocess.run(words, capture_output=True, text=True, check=True, **kw)


def snapshot(name: str, docker: Callable) -> str:
    """The stopped sandbox's system as an image; its tag."""
    tag = f"{where.OWN}:{name}-{time.time_ns() // 1000}"
    blank = [x for key in SECRETS for x in ("--change", f"ENV {key}=")]
    docker("commit", *blank, f"sbx-{name}", tag)
    layers = docker("image", "inspect", "-f", "{{len .RootFS.Layers}} {{.Size}}", tag).stdout.split()
    if int(layers[0]) > MAX_LAYERS:
        docker("rmi", tag, check=False)
        raise RuntimeError(f"its system has {layers[0]} layers, too many for another snapshot; "
                           "take a list of what is installed and use --fresh")
    return tag


def put_in(tag: str, new: str, place: str) -> None:
    """The AgentKennel of the image `new` into the guest's own system, under the same tag."""
    where.have_image(new, place)
    ask = lambda f: json.loads(_run(where.on(place, ["docker", "image", "inspect", "-f", f, new])).stdout or "null")  # noqa: E731
    env = [e.split("=", 1) for e in ask("{{json .Config.Env}}") or []]
    text = f"FROM {tag}\n" + _PUT_IN % new
    text += "".join(f"ENV {k}={json.dumps(v)}\n" for k, v in env if k != "PATH" and k not in SECRETS)
    text += f"ENTRYPOINT {json.dumps(ask('{{json .Config.Entrypoint}}'))}\n"
    _run(where.on(place, ["docker", "build", "-q", "--network", "none", "-t", tag, "-"]), input=text,
         env={**os.environ, "DOCKER_BUILDKIT": "1"})


def base_bytes(image: str, place: str) -> int:
    """How big the clean image is: the rest of a guest's system is what they installed."""
    where.have_image(image, place)
    out = _run(where.on(place, ["docker", "image", "inspect", "-f", "{{len .RootFS.Layers}} {{.Size}}", image])).stdout
    return int(out.split()[1])


def why(exc: BaseException) -> str:
    return (getattr(exc, "stderr", "") or str(exc)).strip()[-300:]


def before_recreate(name: str, info: dict, image: str, place: str, docker: Callable, state: str) -> str:
    """Stops the sandbox and returns its snapshot, with `image`'s AgentKennel when that is
    another one. Fails: the sandbox runs again as it was."""
    if state == "missing":
        return info.get("own_image") or image
    tag = ""
    docker("stop", "-t", "30", f"sbx-{name}")
    try:
        tag = snapshot(name, docker)
        if image != info.get("image"):
            put_in(tag, image, place)
        return tag
    except (subprocess.CalledProcessError, RuntimeError, OSError, ValueError, IndexError) as exc:
        if tag:
            docker("rmi", tag, check=False)
        if state == "running":
            docker("start", f"sbx-{name}")
        raise SystemExit(f"{name}: no snapshot of what is installed there ({why(exc)}); nothing was changed")


def forget_bridge(mnt) -> None:
    """The stopped sandbox's note of its Telegram bridge's process number. An AgentKennel before
    2.12 takes any program with that number in the next sandbox for the bridge, and starts none."""
    # find, not rm: it doesn't follow a link the guest may have put there
    subprocess.run(["sudo", "-n", "find", f"{mnt}/sessions", "-maxdepth", "1", "-name", "tg_bridge.pid", "-delete"],
                   capture_output=True, text=True)
