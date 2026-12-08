"""Agent-neutral session model. Every parser produces this; verify.py only reads this."""
import json
import re
from dataclasses import dataclass, field


@dataclass
class Edit:
    path: str
    tool: str
    new_text: str  # text that should now be in the file ("" if unknown)
    ts: str = ""
    old_text: str = ""  # text the edit replaced ("" for Write)
    replace_all: bool = False  # Edit(replace_all=true): every occurrence of old_text was replaced


@dataclass
class Command:
    cmd: str
    failed: bool
    output: str
    ts: str = ""


@dataclass
class Session:
    agent: str = ""          # "claude" | "codex"
    cwd: str = ""
    first_ts: str = ""
    last_ts: str = ""
    goal: str = ""
    edits: list = field(default_factory=list)
    commands: list = field(default_factory=list)
    todos: list = field(default_factory=list)       # [{content,status}] last todo list
    notes: list = field(default_factory=list)       # (kind, text) from assistant prose
    last_user: str = ""
    skipped: int = 0         # records whose type we do not know (drift indicator)
    types: dict = field(default_factory=dict)       # label -> count, every record seen (content-free census)
    unknown: dict = field(default_factory=dict)     # type -> count, only the types we do not know
    lines: dict = field(default_factory=dict)       # total / torn / non_object line counts


NOTE_KEYS = [
    ("decision", ("decided", "we'll use", "i'll use", "going with", "chose ")),
    ("failed", ("didn't work", "did not work", "doesn't work", "failed because", "ruled out", "abandon")),
    ("next", ("next step", "next:", "still need to", "remaining:")),
]


def add_notes(s, text):
    for sent in text.replace("\n", " ").split(". "):
        low = sent.lower()
        for kind, keys in NOTE_KEYS:
            if any(k in low for k in keys):
                s.notes.append((kind, sent.strip()[:220]))
                break


def read_jsonl(path, stats=None):
    """Yield dict objects, skipping blank, torn or non-object lines.
    If `stats` is a dict it receives counts: total, torn, non_object."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if stats is not None:
                stats["total"] = stats.get("total", 0) + 1
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                if stats is not None:
                    stats["torn"] = stats.get("torn", 0) + 1
                continue  # tolerate torn last line
            if isinstance(ev, dict):
                yield ev
            elif stats is not None:
                stats["non_object"] = stats.get("non_object", 0) + 1


_LABEL_OK = re.compile(r"[A-Za-z0-9_.:\-]{1,40}\Z")


def label(*parts):
    """Census label like 'attachment/hook_success'. Only short identifier-like strings are kept,
    anything else (which could carry content) becomes '?', so a census never leaks session text."""
    return "/".join(p if isinstance(p, str) and _LABEL_OK.match(p) else "?" for p in parts if p is not None)


def tally(s, *parts):
    k = label(*parts)
    s.types[k] = s.types.get(k, 0) + 1
    return k


_EXIT = re.compile(r"(?:exit(?:ed)? (?:with )?code|exit code|exit status)[:\s]+(-?\d+)", re.I)


def exit_failed(text):
    """True if free text reports a non-zero exit code. None if it says nothing."""
    m = _EXIT.search(text or "")
    return None if not m else m.group(1) != "0"


_EXIT_HEAD = re.compile(r"\A\s*Exit code[:\s]+(-?\d+)", re.I)


def exit_failed_head(text):
    """Like exit_failed but only trusts a leading 'Exit code N' (what Claude Code prepends
    to a failed Bash result). Dogfooding: scanning the whole output flagged commands that merely
    printed source code or test logs containing the words 'exit code'."""
    m = _EXIT_HEAD.search(text or "")
    return None if not m else m.group(1) != "0"


def short_cmd(cmd, limit=160):
    """First line only, capped; heredoc bodies made briefs unreadable."""
    lines = (cmd or "").strip().splitlines() or [""]
    head = lines[0][:limit] + ("…" if len(lines[0]) > limit else "")
    return head + (f" (+{len(lines) - 1} more lines)" if len(lines) > 1 else "")


def note_ts(s, ts):
    if ts:
        s.first_ts = s.first_ts or ts
        s.last_ts = ts
