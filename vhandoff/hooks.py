"""Claude Code hook integration.

PreCompact   -> verify the session against the repo, store the brief + a pointer to the transcript.
SessionStart -> re-verify NOW (the repo may have moved on) and inject the brief as context.

Hooks must never break the user's session: every error is swallowed and the exit code is always 0
(a PreCompact hook exiting with code 2 would block compaction).
"""
import hashlib
import json
import os
import sys
import time

from . import parsers, render, verify

MAX_CONTEXT = 8000          # characters injected at SessionStart
MAX_AGE_START = 24 * 3600   # a fresh `startup`/`clear` only picks up a brief younger than this
MAX_AGE_RESUME = 14 * 24 * 3600


def state_dir(home=None):
    return os.environ.get("VHANDOFF_HOME") or os.path.join(home or os.path.expanduser("~"), ".vhandoff")


def _key(cwd):
    return hashlib.sha1(os.path.realpath(cwd).encode()).hexdigest()[:16]


def _record_path(cwd):
    return os.path.join(state_dir(), "briefs", _key(cwd) + ".json")


def build_brief(transcript, repo):
    s = parsers.parse(transcript)
    return render.render(s, verify.verify(s, repo))


def _truncate(text):
    if len(text) <= MAX_CONTEXT:
        return text
    return text[:MAX_CONTEXT].rsplit("\n", 1)[0] + "\n\n[brief truncated by vhandoff]\n"


def pre_compact(event):
    """Write the brief for this session. Returns the record path or None."""
    transcript, cwd = event.get("transcript_path"), event.get("cwd")
    cwd = cwd if isinstance(cwd, str) and cwd else os.getcwd()
    if not isinstance(transcript, str) or not os.path.isfile(transcript):
        return None
    brief = build_brief(transcript, cwd)
    path = _record_path(cwd)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rec = {"transcript": transcript, "session_id": event.get("session_id"), "cwd": os.path.realpath(cwd),
           "trigger": event.get("trigger"), "created": time.time(), "brief": brief}
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, path)
    with open(path[:-5] + ".md", "w") as f:
        f.write(brief)
    return path


def session_start(event):
    """Return the context string to inject, or None when there is nothing worth injecting."""
    cwd = event.get("cwd")
    cwd = cwd if isinstance(cwd, str) and cwd else os.getcwd()
    source = event.get("source")
    source = source if isinstance(source, str) and source else "startup"
    if source == "fork":
        return None  # a fork inherits the whole conversation; injecting a brief would only duplicate it
    try:
        with open(_record_path(cwd)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    age = time.time() - rec.get("created", 0)
    if age > (MAX_AGE_RESUME if source in ("compact", "resume") else MAX_AGE_START):
        return None
    transcript = rec.get("transcript")
    if source in ("startup", "clear") and rec.get("session_id") == event.get("session_id"):
        return None
    try:
        if not transcript or not os.path.isfile(transcript):
            raise OSError("transcript gone")
        brief = build_brief(transcript, cwd)  # re-verified against the repo as it is now
        head = "vhandoff: verified handoff brief, re-checked against the repo just now."
    except Exception:
        brief = rec.get("brief") or ""      # fall back to the brief stored at compaction time
        head = "vhandoff: handoff brief stored at compaction time (could not re-check; treat as stale)."
    if not brief:
        return None
    return _truncate(head + "\n\n" + brief)


def run_hook(name, stdin=None, stdout=None):
    """Entry point for `vhandoff hook <precompact|sessionstart>`. Always returns 0."""
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        raw = stdin.read()
        event = json.loads(raw) if raw.strip() else {}
        if not isinstance(event, dict):
            event = {}
        if name == "precompact":
            # Claude Code uses a PreCompact hook's stdout (exit 0) as compaction instructions, so nothing
            # may reach stdout here, not even a stray print from a library. Mute it for the whole call.
            real = sys.stdout
            try:
                with open(os.devnull, "w") as null:
                    sys.stdout = null
                    pre_compact(event)
            finally:
                sys.stdout = real
        elif name == "sessionstart":
            ctx = session_start(event)
            if ctx:
                stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                                "additionalContext": ctx}}))
    except Exception as e:  # never break the session
        sys.stderr.write(f"vhandoff hook: {type(e).__name__}: {e}\n")
    return 0


# ---- install ---------------------------------------------------------------------------------

EVENTS = {"PreCompact": "precompact", "SessionStart": "sessionstart"}
MARK = "vhandoff hook "


def settings_path(scope, cwd=None, home=None):
    if scope == "user":
        base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home or os.path.expanduser("~"), ".claude")
        return os.path.join(base, "settings.json")
    root = os.path.join(cwd or os.getcwd(), ".claude")
    return os.path.join(root, "settings.local.json" if scope == "local" else "settings.json")


def _is_ours(entry):
    return any(MARK in (h.get("command") or "") for h in entry.get("hooks", []) if isinstance(h, dict))


def apply_settings(cfg, remove=False):
    """Pure function: add (or remove) our hooks in a settings dict. Idempotent."""
    hooks = cfg.setdefault("hooks", {})
    for event, sub in EVENTS.items():
        entries = [e for e in hooks.get(event, []) if not (isinstance(e, dict) and _is_ours(e))]
        if not remove:
            entries.append({"matcher": "" if event == "PreCompact" else "startup|resume|clear|compact",
                            "hooks": [{"type": "command", "command": MARK + sub, "timeout": 60}]})
        if entries:
            hooks[event] = entries
        else:
            hooks.pop(event, None)
    if not hooks:
        cfg.pop("hooks")
    return cfg


def install(scope="user", remove=False, dry_run=False, cwd=None, home=None, out=sys.stdout):
    path = settings_path(scope, cwd, home)
    cfg = {}
    if os.path.exists(path):
        with open(path) as f:
            raw = f.read()
        try:
            cfg = json.loads(raw) if raw.strip() else {}
        except ValueError:
            out.write(f"vhandoff: {path} is not valid JSON; fix it first (nothing changed)\n")
            return 1
    new = json.dumps(apply_settings(cfg, remove), indent=2) + "\n"
    if dry_run:
        out.write(f"# would write {path}\n{new}")
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path) as f, open(path + ".vhandoff.bak", "w") as b:
            b.write(f.read())
    with open(path, "w") as f:
        f.write(new)
    out.write(f"vhandoff: hooks {'removed from' if remove else 'installed in'} {path}\n")
    if not remove:
        out.write("PreCompact writes the brief; SessionStart re-checks it and injects it. Needs `vhandoff` on PATH.\n")
    return 0
