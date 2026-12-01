"""Synthetic Codex rollouts (invented data) in the three shapes the parser must handle."""
import json

PATCH = ("*** Begin Patch\n*** Update File: app.py\n@@\n-    return True\n+    return limiter.check(req)\n"
         "*** Update File: config.py\n@@\n-LIMIT = 100\n+LIMIT = 250\n"
         "*** Add File: scratch_notes.md\n+bucket notes\n*** Delete File: old.py\n*** End Patch")


def _line(ts, typ, payload):
    return {"timestamp": f"2026-01-01T10:0{ts}:00.123Z", "type": typ, "payload": payload}


def _msg(ts, role, text):
    kind = "input_text" if role == "user" else "output_text"
    return _line(ts, "response_item", {"type": "message", "role": role, "content": [{"type": kind, "text": text}]})


def modern(path, version="0.130.0"):
    """v>=0.118: user text in event_msg; shell argv lists; apply_patch as custom_tool_call; update_plan."""
    ev = [
        _line(0, "session_meta", {"id": "abc", "cwd": "/work", "cli_version": version, "git": {"branch": "main"}}),
        _line(0, "response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md instructions for /work"}]}),
        _line(0, "turn_context", {"cwd": "/work", "model": "x"}),
        _line(0, "event_msg", {"type": "user_message", "message": "Add rate limiting to the API handler"}),
        _msg(1, "assistant", "I decided to use a token bucket. Next step: wire config.py LIMIT into it."),
        _line(1, "response_item", {"type": "reasoning", "summary": []}),
        _line(1, "response_item", {"type": "custom_tool_call", "name": "apply_patch", "call_id": "p1", "input": PATCH}),
        _line(1, "response_item", {"type": "custom_tool_call_output", "call_id": "p1", "output": "Done!"}),
        _line(2, "response_item", {"type": "function_call", "name": "shell", "call_id": "c1",
                                    "arguments": json.dumps({"command": ["bash", "-lc", "pytest -q"], "workdir": "/work"})}),
        _line(2, "response_item", {"type": "function_call_output", "call_id": "c1",
                                    "output": json.dumps({"output": "1 failed", "metadata": {"exit_code": 1, "duration_seconds": 0.4}})}),
        _line(2, "response_item", {"type": "function_call", "name": "exec_command", "call_id": "c2",
                                    "arguments": json.dumps({"cmd": "git commit -am 'session work'"})}),
        _line(2, "response_item", {"type": "function_call_output", "call_id": "c2", "output": "Process exited with code 0\nOutput:\nok"}),
        _line(3, "response_item", {"type": "function_call", "name": "update_plan", "call_id": "u1", "arguments": json.dumps({"plan": [
            {"step": "Implement token bucket in ratelimit.py", "status": "in_progress"},
            {"step": "Create docs/limits.md", "status": "pending"},
            {"step": "Add handler", "status": "completed"}]})}),
        _line(3, "event_msg", {"type": "token_count", "info": {}}),
        _line(3, "some_future_type", {"type": "whatever"}),
        _line(3, "compacted", {"message": "summary"}),
    ]
    _write(path, ev)


def old(path):
    """<v0.118: user text in response_item; output as string 'Exit code: N'; shell command as argv without wrapper."""
    ev = [
        _line(0, "session_meta", {"id": "abc", "cwd": "/work", "cli_version": "0.100.0"}),
        _msg(0, "user", "<environment_context>cwd=/work</environment_context>"),
        _msg(0, "user", "Add rate limiting to the API handler"),
        _line(1, "response_item", {"type": "function_call", "name": "shell", "call_id": "c1",
                                    "arguments": json.dumps({"command": ["pytest", "-q"]})}),
        _line(1, "response_item", {"type": "function_call_output", "call_id": "c1", "output": "Exit code: 2\nWall time: 1 seconds\nOutput:\nboom"}),
        _line(2, "response_item", {"type": "function_call", "name": "shell", "call_id": "p2",
                                    "arguments": json.dumps({"command": ["apply_patch", PATCH]})}),
    ]
    _write(path, ev)


def bare(path):
    """Oldest shape: no envelope, first line is bare meta."""
    ev = [
        {"id": "abc", "timestamp": "2026-01-01T10:00:00Z", "instructions": "..."},
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Add rate limiting"}]},
        {"type": "function_call", "name": "shell", "call_id": "c1", "arguments": json.dumps({"command": ["ls"]})},
        {"type": "function_call_output", "call_id": "c1", "output": json.dumps({"output": "x", "metadata": {"exit_code": 1}})},
        {"record_type": "state"},
    ]
    _write(path, ev)


def _write(path, ev):
    with open(path, "w") as f:
        for e in ev:
            f.write(json.dumps(e) + "\n")
        f.write('{"timestamp":"2026-')  # torn final line
