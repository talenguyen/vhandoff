import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import fixture, codex_fixture
from vhandoff import parsers, verify
from vhandoff.parsers import codex


class CodexParsers(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def path(self, name):
        return os.path.join(self.d, name)

    def test_modern(self):
        p = self.path("m.jsonl"); codex_fixture.modern(p)
        self.assertEqual(parsers.detect(p), "codex")
        s = parsers.parse(p)
        self.assertEqual((s.agent, s.cwd), ("codex", "/work"))
        self.assertEqual(s.goal, "Add rate limiting to the API handler")  # AGENTS.md injection skipped
        self.assertEqual([c.cmd for c in s.commands], ["pytest -q", "git commit -am 'session work'"])
        self.assertEqual([c.failed for c in s.commands], [True, False])
        self.assertEqual({(e.path, e.tool) for e in s.edits},
                         {("app.py", "Edit"), ("config.py", "Edit"), ("scratch_notes.md", "Write"), ("old.py", "Delete")})
        self.assertEqual(s.todos[0], {"content": "Implement token bucket in ratelimit.py", "status": "in_progress"})
        self.assertTrue(any(k == "decision" for k, _ in s.notes))
        self.assertEqual(s.last_ts, "2026-01-01T10:03:00.123Z")

    def test_old_version_branch(self):
        p = self.path("o.jsonl"); codex_fixture.old(p)
        s = parsers.parse(p)
        self.assertEqual(s.goal, "Add rate limiting to the API handler")  # from response_item, env context skipped
        self.assertTrue(s.commands[0].failed)
        self.assertEqual(s.commands[0].cmd, "pytest -q")
        self.assertEqual(len(s.edits), 4)  # apply_patch routed through shell

    def test_user_message_in_both_places_counted_once(self):
        p = self.path("b.jsonl")
        codex_fixture._write(p, [
            codex_fixture._line(0, "session_meta", {"cwd": "/w", "cli_version": "0.118.0"}),
            codex_fixture._msg(0, "user", "hello"),
            codex_fixture._line(0, "event_msg", {"type": "user_message", "message": "hello"}),
            codex_fixture._line(1, "event_msg", {"type": "user_message", "message": "second"})])
        s = parsers.parse(p)
        self.assertEqual((s.goal, s.last_user), ("hello", "second"))

    def test_bare_items_and_unknown_records(self):
        p = self.path("bare.jsonl"); codex_fixture.bare(p)
        self.assertEqual(parsers.detect(p), "codex")
        s = parsers.parse(p)
        self.assertEqual(s.goal, "Add rate limiting")
        self.assertTrue(s.commands[0].failed)

    def test_patch_parser(self):
        es = codex.parse_patch(codex_fixture.PATCH)
        cfg = [e for e in es if e.path == "config.py"][0]
        self.assertEqual((cfg.old_text, cfg.new_text), ("LIMIT = 100", "LIMIT = 250"))
        self.assertEqual(codex.parse_patch("*** Begin Patch\n*** Update File: a.py\n*** Move to: b.py\n@@\n-x\n+y\n*** End Patch")[0].path, "b.py")

    def test_garbage_does_not_crash(self):
        p = self.path("g.jsonl")
        with open(p, "w") as f:
            f.write('[1,2]\n"str"\n{"type":"response_item","payload":"oops"}\n{"type":"response_item","payload":{"type":"function_call","name":"shell","arguments":"{not json"}}\n\n')
        s = parsers.parse(p, "codex")
        self.assertEqual((s.edits, s.commands), ([], []))

    def test_codex_claims_verified_against_repo(self):
        repo = os.path.join(self.d, "repo"); fixture.make_repo(repo)
        p = self.path("m.jsonl"); codex_fixture.modern(p)
        c = verify.verify(parsers.parse(p), repo)
        st = {x.text: x.status for x in c if x.section == "files"}
        self.assertEqual(st["app.py"], "ok")
        self.assertEqual(st["config.py"], "stale")   # LIMIT = 100 in repo, session claimed 250
        self.assertEqual(st["old.py"], "ok")          # deleted file is gone
        self.assertEqual(st["scratch_notes.md"], "stale")
        self.assertTrue(any(x.section == "failing" and x.status == "rerun" for x in c))

    def test_cli_codex_end_to_end_and_discovery(self):
        from vhandoff import cli
        repo = os.path.join(self.d, "repo"); fixture.make_repo(repo)
        home = os.path.join(self.d, "home"); day = os.path.join(home, ".codex", "sessions", "2026", "01", "01")
        os.makedirs(day)
        other, mine = os.path.join(day, "rollout-a.jsonl"), os.path.join(day, "rollout-b.jsonl")
        codex_fixture.modern(mine)
        codex_fixture.modern(other)
        txt = open(other).read().replace('"cwd": "/work"', '"cwd": "/elsewhere"')
        open(other, "w").write(txt)
        os.utime(other, (3000, 3000)); os.utime(mine, (2000, 2000))
        txt = open(mine).read().replace('"/work"', json.dumps(os.path.realpath(repo)))
        open(mine, "w").write(txt)
        self.assertEqual(cli.find_latest_codex_session(repo, home), mine)
        import subprocess
        out = subprocess.run([sys.executable, "-m", "vhandoff", mine, "--repo", repo], capture_output=True, text=True,
                             cwd=os.path.join(os.path.dirname(__file__), ".."))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("[STALE] config.py", out.stdout)


class ClaudeDrift(unittest.TestCase):
    def test_resume_replay_dedupe_unknown_types_and_list_content(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "s.jsonl")
        tu = {"type": "tool_use", "id": "t1", "name": "Edit", "input": {"file_path": "a.py", "old_string": "x", "new_string": "y = 1"}}
        a1 = {"type": "assistant", "uuid": "u2", "timestamp": "2026-01-01T10:00:01Z", "message": {"content": [tu]}}
        ev = [
            {"type": "user", "uuid": "u1", "timestamp": "2026-01-01T10:00:00Z", "message": {"content": [{"type": "text", "text": "Fix a.py"}]}},
            a1,
            {"type": "future-thing", "uuid": "u9", "x": 1},
            {"type": "summary", "summary": "old"},
            {"type": "user", "uuid": "u3", "message": {"content": "<command-name>/clear</command-name>"}},
            {"type": "user", "uuid": "u4", "isCompactSummary": True, "message": {"content": "This session is being continued..."}},
            a1,                                                  # replayed with the same uuid after --resume
            dict(a1, uuid="u5"),                                 # same tool_use split across a new line
            {"type": "assistant", "uuid": "u6", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "MultiEdit",
                "input": {"file_path": "b.py", "edits": [{"old_string": "1", "new_string": "aaa = 1"}, {"old_string": "2", "new_string": "bbb = 2"}]}}]}},
            {"type": "assistant", "uuid": "u7", "message": {"content": "plain string content"}},
            {"type": "assistant", "uuid": "u8", "message": None},
        ]
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(e) for e in ev) + "\n")
        s = parsers.parse(p)
        self.assertEqual(parsers.detect(p), "claude")
        self.assertEqual(s.goal, "Fix a.py")
        self.assertEqual(s.last_user, "Fix a.py")
        self.assertEqual([(e.path, e.new_text) for e in s.edits], [("a.py", "y = 1"), ("b.py", "aaa = 1"), ("b.py", "bbb = 2")])
        self.assertEqual(s.skipped, 1)  # only the unknown type counts



class RealDataRegression(unittest.TestCase):
    def test_simonw_claude_sample(self):
        p = os.path.join(os.path.dirname(__file__), "data", "simonw_sample_session.jsonl")
        self.assertEqual(parsers.detect(p), "claude")
        s = parsers.parse(p)
        self.assertEqual(s.goal, "Create a hello world function")
        self.assertEqual(s.cwd, "/project")
        self.assertTrue(any("git commit" in c.cmd for c in s.commands))
        self.assertEqual([e.path for e in s.edits], ["/project/hello.py"])

    def test_outside_repo_path_stays_absolute(self):
        self.assertEqual(verify._rel("/repo", "/other/x.py"), "/other/x.py")
        self.assertEqual(verify._rel("/repo", "/repo/a/x.py"), "a/x.py")

    def test_exec_command_end_sets_exit_status(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "r.jsonl")
        L = [{"timestamp": "2026-01-01T00:00:00Z", "type": "session_meta", "payload": {"id": "x", "cwd": "/w", "cli_version": "0.118.0"}},
             {"timestamp": "2026-01-01T00:00:01Z", "type": "response_item", "payload": {"type": "function_call", "name": "shell", "call_id": "c1", "arguments": json.dumps({"command": ["bash", "-lc", "pytest -q"]})}},
             {"timestamp": "2026-01-01T00:00:02Z", "type": "event_msg", "payload": {"type": "exec_command_end", "call_id": "c1", "exit_code": 1, "aggregated_output": "1 failed"}}]
        open(p, "w").write("\n".join(json.dumps(x) for x in L) + "\n")
        s = parsers.parse(p)
        self.assertEqual((s.commands[0].cmd, s.commands[0].failed), ("pytest -q", True))

    def test_nameless_call_with_command_is_shell(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "r.jsonl")
        L = [{"timestamp": "2024-01-01T00:00:00Z", "type": "response_item", "payload": {"type": "function_call", "arguments": json.dumps({"command": ["bash", "-lc", "echo hi"], "workdir": "."})}}]
        open(p, "w").write(json.dumps(L[0]) + "\n")
        s = parsers.parse(p, "codex")
        self.assertEqual([c.cmd for c in s.commands], ["echo hi"])

if __name__ == "__main__":
    unittest.main()
