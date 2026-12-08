"""Codex CLI rollout JSONL (~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<uuid>.jsonl).

Format notes (community-documented, unofficial, drifts between versions):
- Modern lines: {"timestamp", "type": session_meta|turn_context|response_item|event_msg|compacted, "payload": {...}}.
- Oldest rollouts: no envelope, each line is the payload itself (first line is the meta).
- User text: response_item/message(role=user) in old versions; event_msg/user_message since ~v0.118.
  Both can appear, so consecutive duplicates are dropped. Injected context (AGENTS.md, environment) is skipped.
- Commands: function_call name shell (argv list) / exec_command / shell_command (string), output in
  function_call_output keyed by call_id. Files: custom_tool_call apply_patch (or apply_patch passed through shell).
- Plan: function_call update_plan -> todos.
"""
import json
import re
from ..model import Session, Edit, Command, add_notes, read_jsonl, exit_failed, note_ts, tally, label

_INJECTED = re.compile(r"^\s*(<environment_context|<user_instructions|<INSTRUCTIONS|# AGENTS\.md|<turn_aborted|<user_shell_command)")
_PATCH_FILE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+?)\s*$")
_PATCH_MOVE = re.compile(r"^\*\*\* Move to: (.+?)\s*$")
_SHELL_WRAP = re.compile(r"^(?:/\S*/)?(?:ba|z)?sh$")


def parse_patch(text, ts=""):
    """Turn an apply_patch body into Edit objects (one per file)."""
    edits, cur = [], None

    def flush():
        if cur:
            op, path, old, new = cur["op"], cur["path"], cur["old"], cur["new"]
            if op == "Delete":
                edits.append(Edit(path, "Delete", "", ts, ""))
            else:
                edits.append(Edit(path, "Write" if op == "Add" else "Edit", "\n".join(new), ts, "\n".join(old)))

    for line in text.splitlines():
        m = _PATCH_FILE.match(line)
        if m:
            flush()
            cur = {"op": m.group(1), "path": m.group(2), "old": [], "new": []}
            continue
        if line.startswith("*** End Patch") or line.startswith("*** Begin Patch"):
            continue
        mv = _PATCH_MOVE.match(line)
        if mv and cur:
            cur["path"] = mv.group(1)  # claim is about where the file ended up
            continue
        if cur is None or line.startswith("@@"):
            continue
        if line.startswith("+"):
            cur["new"].append(line[1:])
        elif line.startswith("-"):
            cur["old"].append(line[1:])
        elif line.startswith(" "):
            pass  # context line
    flush()
    return edits


def _payload(ev):
    p = ev.get("payload")
    return p if isinstance(p, dict) else ev   # bare-item rollouts have no envelope


def _args(p):
    a = p.get("arguments", p.get("input"))
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            return {"_raw": a}
    return a if isinstance(a, dict) else {}


def _command_text(a):
    c = a.get("command", a.get("cmd"))
    if isinstance(c, list):
        c = [str(x) for x in c]
        if len(c) >= 3 and _SHELL_WRAP.match(c[0]) and c[1] in ("-c", "-lc", "-ic"):
            return c[2]
        return " ".join(c)
    return c if isinstance(c, str) else ""


def _output(p):
    """(text, failed|None) from a function_call_output payload; output is a string or JSON string."""
    o = p.get("output")
    failed = None
    if isinstance(o, dict):
        data = o
    else:
        data = None
        if isinstance(o, str) and o.lstrip().startswith("{"):
            try:
                data = json.loads(o)
            except ValueError:
                data = None
    if isinstance(data, dict):
        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        code = meta.get("exit_code", data.get("exit_code"))
        if isinstance(code, int):
            failed = code != 0
        o = data.get("output", data.get("stdout", ""))
    text = o if isinstance(o, str) else json.dumps(o) if o is not None else ""
    if failed is None:
        failed = exit_failed(text)
    return text, failed


def _msg_text(p):
    c = p.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def _version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:3])


def parse(path):
    s = Session(agent="codex")
    pending = {}          # call_id -> Command
    last_user_text = None
    version = ()
    for ev in read_jsonl(path, s.lines):
        ts = ev.get("timestamp", "")
        if isinstance(ts, str):
            note_ts(s, ts)
        kind = ev.get("type")
        p = _payload(ev)
        sub = p.get("type") if isinstance(p, dict) else None
        envelope = p is not ev
        tally(s, kind if isinstance(kind, str) else None, sub if isinstance(sub, str) else None)
        if envelope and kind == "session_meta" or (not envelope and "instructions" in ev and "id" in ev):
            s.cwd = p.get("cwd") or s.cwd
            version = _version_tuple(p.get("cli_version"))
            continue
        if kind == "turn_context":
            s.cwd = p.get("cwd") or s.cwd
            continue
        if kind == "compacted":
            continue
        # user text
        text = None
        if kind == "event_msg" and sub == "user_message":
            text = p.get("message") if isinstance(p.get("message"), str) else _msg_text(p)
        elif sub == "message" and p.get("role") == "user" and (kind in ("response_item", None) or not envelope):
            text = _msg_text(p)
        if text is not None:
            t = text.strip()
            if t and not _INJECTED.match(t) and t != last_user_text:
                s.goal = s.goal or t
                s.last_user = last_user_text = t
            continue
        if sub == "message" and p.get("role") == "assistant":
            add_notes(s, _msg_text(p))
        elif sub == "agent_message" and kind == "event_msg" and isinstance(p.get("message"), str):
            pass  # duplicates response_item assistant message; ignored on purpose
        elif sub in ("function_call", "custom_tool_call", "local_shell_call"):
            name, a = p.get("name") or ("shell" if sub == "local_shell_call" else ""), _args(p)
            if not name and isinstance(a, dict) and "command" in a:
                name = "shell"   # nameless call carrying a command (seen in public snippets)
            cid = p.get("call_id") or p.get("id")
            if sub == "local_shell_call" and isinstance(p.get("action"), dict):
                a = p["action"]
            if name == "apply_patch" or (sub == "custom_tool_call" and "*** Begin Patch" in str(p.get("input", ""))):
                body = p.get("input") if isinstance(p.get("input"), str) else a.get("input", a.get("patch", a.get("_raw", "")))
                s.edits += parse_patch(body or "", ts)
            elif name == "update_plan":
                plan = a.get("plan")
                if isinstance(plan, list):
                    s.todos = [{"content": str(i.get("step", "")), "status": i.get("status", "pending")}
                               for i in plan if isinstance(i, dict)]
            elif name in ("shell", "exec_command", "shell_command", "container.exec", "local_shell"):
                cmd = _command_text(a)
                if not cmd:
                    continue
                if "*** Begin Patch" in cmd:      # apply_patch routed through the shell tool
                    s.edits += parse_patch(cmd[cmd.index("*** Begin Patch"):], ts)
                    continue
                c = Command(cmd, False, "", ts)
                s.commands.append(c)
                if cid:
                    pending[cid] = c
            else:
                if name == "":
                    s.skipped += 1
                    k = label(kind, sub)
                    s.unknown[k] = s.unknown.get(k, 0) + 1
        elif sub == "exec_command_end" and kind == "event_msg":
            # newer Codex (protocol.rs ExecCommandEndEvent): call_id, exit_code, aggregated_output
            c = pending.get(p.get("call_id"))
            if c:
                code = p.get("exit_code")
                c.failed = isinstance(code, int) and code != 0
                if isinstance(p.get("aggregated_output"), str):
                    c.output = p["aggregated_output"][-400:]
        elif sub in ("function_call_output", "custom_tool_call_output"):
            c = pending.get(p.get("call_id"))
            if c:
                out, failed = _output(p)
                c.output = out[-400:]
                c.failed = bool(failed)
        elif kind not in ("response_item", "event_msg") and not envelope:
            if sub not in ("reasoning", None):
                s.skipped += 1
                k = label(kind, sub)
                s.unknown[k] = s.unknown.get(k, 0) + 1
    return s
