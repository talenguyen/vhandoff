"""Claude Code session JSONL (~/.claude/projects/<slug>/<uuid>.jsonl).

Drift tolerance: unknown line types are ignored; resumed sessions replay old lines with the
same uuid (deduped); one assistant message can span several lines (tool_use ids are deduped);
user content may be a string or a list of blocks; tool_result content may be string or list.
"""
import re
from ..model import Session, Edit, Command, add_notes, read_jsonl, exit_failed_head, note_ts

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
# user-role lines that are not the human talking
_NOISE = re.compile(r"^\s*(<command-|<local-command|<system-reminder|Caveat:|\[Request interrupted)")


def _text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(b.get("text", "") for b in content
                     if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))


def _result_text(c):
    return _text(c) if isinstance(c, list) else str(c or "")


def _edit_pairs(name, inp):
    if name == "Write":
        return [("", inp.get("content", ""))]
    if name == "MultiEdit":
        return [(e.get("old_string", ""), e.get("new_string", "")) for e in inp.get("edits") or [] if isinstance(e, dict)]
    if name == "NotebookEdit":
        return [("", inp.get("new_source", ""))]
    return [(inp.get("old_string", ""), inp.get("new_string", ""))]


def parse(path):
    s = Session(agent="claude")
    pending = {}                 # tool_use_id -> Command
    seen_uuid, seen_tool = set(), set()
    for ev in read_jsonl(path):
        uid = ev.get("uuid")
        if uid:
            if uid in seen_uuid:
                continue         # replayed history from a resumed session
            seen_uuid.add(uid)
        kind = ev.get("type")
        if kind not in ("user", "assistant"):
            if kind not in ("summary", "system", "file-history-snapshot", "queue-operation",
                        "rate_limit_event", "tool_progress", "result", "progress", "attachment",
                        "permission-mode", "last-prompt", "custom-title", "agent-name"):
                s.skipped += 1
            continue
        ts = ev.get("timestamp", "")
        if isinstance(ts, str):
            note_ts(s, ts)
        s.cwd = ev.get("cwd") or s.cwd
        msg = ev.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if kind == "user":
            blocks = content if isinstance(content, list) else []
            for b in blocks:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    cmd = pending.get(b.get("tool_use_id"))
                    if cmd:
                        out = _result_text(b.get("content"))
                        cmd.output = out[-400:]
                        cmd.failed = bool(b.get("is_error")) or bool(exit_failed_head(out))
            has_result = any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks)
            if not has_result and not ev.get("isMeta") and not ev.get("isCompactSummary") and not ev.get("isSidechain"):
                t = _text(content).strip()
                if t and not _NOISE.match(t):
                    s.goal = s.goal or t
                    s.last_user = t
        elif isinstance(content, list):
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and isinstance(b.get("text"), str):
                    add_notes(s, b["text"])
                elif b.get("type") == "tool_use":
                    tid = b.get("id")
                    if tid:
                        if tid in seen_tool:
                            continue
                        seen_tool.add(tid)
                    name, inp = b.get("name"), b.get("input")
                    if not isinstance(inp, dict):
                        continue
                    target = inp.get("file_path") or inp.get("notebook_path")
                    if name in FILE_TOOLS and target:
                        for old, new in _edit_pairs(name, inp):
                            s.edits.append(Edit(target, name, new or "", ts, old or "", bool(inp.get("replace_all"))))
                    elif name == "Bash" and inp.get("command"):
                        c = Command(inp["command"], False, "", ts)
                        s.commands.append(c)
                        if tid:
                            pending[tid] = c
                    elif name == "TodoWrite":
                        s.todos = [t for t in inp.get("todos") or [] if isinstance(t, dict)]
    return s
