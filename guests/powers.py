"""How much of root's power a sandbox's root has (docs/guests-off-root.md, step 1).

Docker gives a container's root 14 capabilities; guests need 8 of them (measured with
guests/scripts/e2e_caps.sh). New sandboxes get the short list. The registry remembers it as
`short_caps`, so a guest from before it keeps Docker's own list until somebody decides:

    guestctl recreate NAME --powers docker     # Docker's 14: an SSH server inside, raw scans
    guestctl recreate NAME --powers short      # back to the 8
"""
SHORT = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID",
         "NET_BIND_SERVICE")
CHOICES = ("short", "docker")
HELP = "root's powers inside: the short list, or all that Docker gives (guests/powers.py)"


def docker_args(short: bool) -> list:
    """The `docker run` options for it; nothing for Docker's own list."""
    if not short:
        return []
    return ["--cap-drop", "ALL"] + [x for cap in SHORT for x in ("--cap-add", cap)]


def wanted(info: dict, choice) -> bool:
    """Short or not for this guest: what was asked now, else what its registry entry says."""
    return choice == "short" if choice else bool(info.get("short_caps"))
