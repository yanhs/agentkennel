"""Taking out what install_guards.py wrote into ~/.claude: the hooks in settings.json and the
rules in CLAUDE.md. What was there before is put back byte for byte when nothing else changed
since (the copy backup_once() kept); otherwise only our parts go and the rest stays."""
import json
import os
import re
import shutil

from claude_md import CLAUDE_MD, OWN_BLOCKS, OWN_HEADERS, SERVICES_MARK, SERVICES_MD
from retired_rules import BASE_WAS, REPLACED, SERVICES_WAS

MARK_LINE = re.compile(r"^<!-- agent(?:kennel|deck)-[a-z-]+ -->[ \t]*\n(?!## )", re.M)


def is_ours(cmd, hooks_dir, guards) -> bool:
    return any(os.path.join(hooks_dir, g) in (cmd or "") for g in guards)


def strip_ours(hooks: dict, hooks_dir: str, guards) -> dict:
    out = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            out[event] = groups
            continue
        kept = []
        for g in groups:
            if not isinstance(g, dict) or not isinstance(g.get("hooks"), list):
                kept.append(g)
                continue
            hs = [h for h in g["hooks"]
                  if not (isinstance(h, dict) and is_ours(h.get("command", ""), hooks_dir, guards))]
            if hs:
                kept.append(dict(g, hooks=hs))
        if kept:
            out[event] = kept
    return out


def same_settings(a: dict, b: dict) -> bool:
    """The same settings, whatever the order; no hooks and an empty hooks block are the same."""
    def plain(d):
        d = dict(d)
        d["hooks"] = strip_ours(d["hooks"], "", ()) if isinstance(d.get("hooks"), dict) else d.get("hooks")
        return {k: v for k, v in d.items() if k != "hooks" or v}
    return plain(a) == plain(b)


def _pattern(block: str) -> str:
    """The block's exact text, its paths and mark whatever they are."""
    parts = re.split(r"(\{mark\}|\{tracker\}|\{dir\})", block)
    return "".join({"{mark}": r"<!-- agent(?:kennel|deck)-[a-z-]+ -->"}.get(p, r"[^\n]*")
                   if p in ("{mark}", "{tracker}", "{dir}") else re.escape(p) for p in parts)


def remove_rules(text: str) -> str:
    """A CLAUDE.md without the blocks AgentKennel wrote; a block a person edited stays."""
    for base in (CLAUDE_MD, *BASE_WAS):
        text = re.sub(r"\A" + _pattern(base), "", text)
    blocks = [b for _, b in OWN_BLOCKS] + [SERVICES_MD, *SERVICES_WAS] + [was for _, was, _ in REPLACED]
    for b in blocks:
        text = re.sub(r"\n?" + _pattern(b), "", text)
    text = MARK_LINE.sub("", text)
    first, _, rest = text.partition("\n")
    if first.strip() in OWN_HEADERS and not re.search(r"\S", rest):
        return ""
    return text


def _read(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def backup_once(backup_dir, settings, claude_md, hooks_dir, guards) -> None:
    """The person's files before the first install; a file with something of ours in it is
    not a copy of theirs."""
    for path in (settings, claude_md):
        if not path or not os.path.isfile(path):
            continue
        try:
            text = _read(path)
        except (OSError, UnicodeDecodeError):
            continue
        if any(os.path.join(hooks_dir, g) in text for g in guards) or "<!-- agentkennel-" in text \
                or "<!-- agentdeck-" in text or text.startswith(OWN_HEADERS):
            continue
        os.makedirs(backup_dir, mode=0o700, exist_ok=True)
        shutil.copy2(path, os.path.join(backup_dir, os.path.basename(path)))


def _was(backup_dir, path):
    p = os.path.join(backup_dir, os.path.basename(path)) if backup_dir else ""
    return p if p and os.path.isfile(p) else ""


def _put_back(copy, path):
    with open(copy, "rb") as src, open(path, "wb") as dst:       # into the file: a link stays one
        shutil.copyfileobj(src, dst)


def take_out(settings, claude_md, hooks_dir, guards, backup_dir="") -> int:
    from install_guards import load, write_json
    data, ok = load(settings)
    if not ok:
        print(f"[agentkennel] {settings} is not valid JSON; left unchanged: take the hooks of "
              f"{hooks_dir} out by hand")
    elif os.path.exists(settings):
        new = dict(data)
        hooks = data.get("hooks")
        if isinstance(hooks, dict):
            new["hooks"] = strip_ours(hooks, hooks_dir, guards)
            if not new["hooks"]:
                new.pop("hooks")
        copy = _was(backup_dir, settings)
        if copy and same_settings(new, load(copy)[0] or {}):
            _put_back(copy, settings)
        elif new != data and not new and not copy:
            os.unlink(settings)                    # it was ours alone
        elif new != data:
            write_json(settings, new)
    if claude_md and os.path.isfile(claude_md):
        text = _read(claude_md)
        left, copy = remove_rules(text), _was(backup_dir, claude_md)
        if copy and left.strip() == _read(copy).strip():
            _put_back(copy, claude_md)
        elif left != text and not left.strip() and not copy:
            os.unlink(claude_md)
        elif left != text:
            with open(claude_md, "w", encoding="utf-8", newline="") as f:
                f.write(left)
        if "agentkennel-" in left or "agentdeck-" in left or left.startswith(OWN_HEADERS):
            print(f"[agentkennel] {claude_md}: kept the AgentKennel sections you edited; "
                  "delete them by hand if you do not want them")
    if backup_dir and os.path.isdir(backup_dir):
        for path in (settings, claude_md):
            copy = _was(backup_dir, path) if path else ""
            if copy:
                os.unlink(copy)
        if not os.listdir(backup_dir):
            os.rmdir(backup_dir)
    return 0
