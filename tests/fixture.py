"""Synthetic fixtures only: a temp git repo + a hand-written session in Claude Code JSONL shape."""
import json
import os
import subprocess


def _w(root, n, t):
    with open(os.path.join(root, n), "w") as f:
        f.write(t)


def sh(root, *a, date=None):
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@e.x", *a],
                   check=True, capture_output=True, env=env)


def make_repo(root):
    os.makedirs(root, exist_ok=True)
    sh(root, "init", "-q")
    w = lambda n, t: _w(root, n, t)
    w("app.py", "def handle(req):\n    return limiter.check(req)\n")
    w("ratelimit.py", "class Limiter:\n    def check(self, req):\n        return True  # TODO: token bucket\n")
    w("config.py", "LIMIT = 100\n")
    w("test_app.py", "def test_ok():\n    assert True\n")
    sh(root, "add", "-A"); sh(root, "commit", "-qm", "session work", date="2026-01-01T10:03:30Z")


def _u(text, ts):
    return {"type": "user", "timestamp": ts, "cwd": "/work", "message": {"role": "user", "content": text}}


def _a(blocks, ts):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": blocks}}


def _tr(i, out, err, ts):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": i, "content": out, "is_error": err}]}}


def make_session(path):
    t = lambda n: f"2026-01-01T10:0{n}:00Z"
    ev = [
        _u("Add rate limiting to the API handler", t(0)),
        _a([{"type": "text", "text": "I decided to use a token bucket instead of a fixed window. Next step: wire config.py LIMIT into it."},
            {"type": "tool_use", "id": "e1", "name": "Edit", "input": {"file_path": "app.py", "old_string": "x", "new_string": "return limiter.check(req)"}},
            {"type": "tool_use", "id": "e2", "name": "Edit", "input": {"file_path": "config.py", "old_string": "x", "new_string": "LIMIT = 250"}},
            {"type": "tool_use", "id": "e3", "name": "Write", "input": {"file_path": "scratch_notes.md", "content": "bucket notes"}},
            {"type": "tool_use", "id": "e4", "name": "Edit", "input": {"file_path": "ratelimit.py", "old_string": "x", "new_string": "class Limiter:"}}], t(1)),
        _a([{"type": "tool_use", "id": "b1", "name": "Bash", "input": {"command": "pytest -q"}}], t(2)),
        _tr("b1", "FAILED test_app.py::test_ok - Exit code 1", True, t(2)),
        _a([{"type": "tool_use", "id": "g1", "name": "Bash", "input": {"command": "git commit -am 'session work'"}}], t(3)),
        _a([{"type": "text", "text": "The fixed window approach didn't work because bursts at the boundary slip through."},
            {"type": "tool_use", "id": "t1", "name": "TodoWrite", "input": {"todos": [
                {"content": "Implement token bucket in ratelimit.py", "status": "in_progress"},
                {"content": "Create docs/limits.md", "status": "pending"},
                {"content": "Update changelog", "status": "pending"},
                {"content": "Add handler", "status": "completed"}]}}], t(3)),
    ]
    with open(path, "w") as f:
        for e in ev:
            f.write(json.dumps(e) + "\n")
        f.write('{"type":"user","tim')  # torn final line, as after a crash


def drift(root):
    """Things that happen after the session ended."""
    w = lambda n, t: _w(root, n, t)
    w("config.py", "LIMIT = 100\n")                 # edit reverted
    os.remove(os.path.join(root, "scratch_notes.md")) if os.path.exists(os.path.join(root, "scratch_notes.md")) else None
    w("ratelimit.py", "class Limiter:\n    def check(self, req):\n        return self.bucket.take()\n")  # TODO done
    sh(root, "add", "-A"); sh(root, "commit", "-qm", "teammate: finish limiter", date="2026-01-02T09:00:00Z")
    w("README.md", "hi\n")  # uncommitted foreign change
