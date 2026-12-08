import json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import fixture
from vhandoff import session, verify, render


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.repo = os.path.join(self.d, "repo")
        fixture.make_repo(self.repo)
        # scratch_notes.md was written in session and never committed -> missing
        self.jl = os.path.join(self.d, "s.jsonl")
        fixture.make_session(self.jl)
        self.s = session.parse(self.jl)

    def by(self, claims, sec, sub):
        return [c for c in claims if c.section == sec and sub in c.text][0]

    def test_parse_survives_torn_line(self):
        self.assertEqual(self.s.goal, "Add rate limiting to the API handler")
        self.assertEqual(len(self.s.edits), 4)
        self.assertTrue(self.s.commands[0].failed)

    def test_fresh_repo(self):
        c = verify.verify(self.s, self.repo)
        self.assertEqual(self.by(c, "files", "app.py").status, "ok")
        self.assertEqual(self.by(c, "files", "config.py").status, "stale")  # LIMIT = 100 != 250
        self.assertEqual(self.by(c, "files", "scratch_notes.md").status, "stale")  # never existed
        self.assertEqual(self.by(c, "failing", "pytest").status, "rerun")

    def test_todos_checked(self):
        fixture.drift(self.repo)
        c = verify.verify(self.s, self.repo)
        self.assertEqual(self.by(c, "todos", "token bucket").status, "unverified")   # no TODO markers left: not proof it is done
        self.assertEqual(self.by(c, "todos", "docs/limits.md").status, "ok")    # still missing
        self.assertEqual(self.by(c, "todos", "changelog").status, "unverified")
        self.assertFalse([x for x in c if "Add handler" in x.text])

    def test_drift(self):
        fixture.drift(self.repo)
        c = verify.verify(self.s, self.repo)
        drift = [x.text for x in c if x.section == "drift"]
        self.assertTrue(any("uncommitted" in t and "README.md" in t for t in drift))
        # exactly one foreign commit: the session's own "session work" commit is not drift
        commits = [x for x in c if x.section == "drift" and "commit(s)" in x.text]
        self.assertEqual(len(commits), 1)
        self.assertTrue(commits[0].text.startswith("1 commit"))
        self.assertIn("teammate", commits[0].why)
        self.assertNotIn("session work", commits[0].why)

    def test_find_latest_session(self):
        from vhandoff import cli
        home = os.path.join(self.d, "home")
        slug = "".join(ch if ch.isalnum() else "-" for ch in os.path.realpath(self.repo))
        pd = os.path.join(home, ".claude", "projects", slug)
        os.makedirs(pd)
        old, new = os.path.join(pd, "a.jsonl"), os.path.join(pd, "b.jsonl")
        for p_, t in ((old, 1000), (new, 2000)):
            open(p_, "w").close(); os.utime(p_, (t, t))
        self.assertEqual(cli.find_latest_session(self.repo, home), new)
        self.assertIsNone(cli.find_latest_session(self.d, home))

    def test_no_drift_on_fresh_repo(self):
        c = verify.verify(self.s, self.repo)
        self.assertFalse([x for x in c if x.section == "drift"])

    def test_edit_state_robust(self):
        E = session.Edit
        es = verify.edit_state
        self.assertEqual(es(E("f", "Edit", "x = 1", "", "x = 0"), "y = 2\n")[0], "gone")       # absent is certain
        self.assertEqual(es(E("f", "Edit", "x = 1", "", "x = 0 # old"), "x = 0 # old\n")[0], "gone")  # old is back
        self.assertEqual(es(E("f", "Edit", "return  a +  b", "", "return 0"), "return a + b\n")[0], "present")  # whitespace
        self.assertEqual(es(E("f", "Edit", "x = 1", "", "q"), "xx = 10\n")[0], "weak")  # substring of longer tokens
        self.assertEqual(es(E("f", "Edit", "x = 1", "", "q"), "a\nx = 1\n")[0], "present")
        multi = "def f():\n    a = compute_alpha()\n    b = compute_beta()\n    return a + b\n"
        self.assertEqual(es(E("f", "Write", multi), multi.replace("compute_beta", "other"))[0], "present")  # 3/4 lines
        self.assertEqual(es(E("f", "Write", multi), "nothing here\n")[0], "gone")
        self.assertEqual(es(E("f", "Edit", "", "", "removed_function_body()"), "removed_function_body()\n")[0], "gone")
        self.assertEqual(es(E("f", "Edit", "", "", "removed_function_body()"), "other\n")[0], "present")

    def test_every_edit_checked_not_just_last(self):
        p = os.path.join(self.d, "m.jsonl")
        ev = [{"type": "assistant", "timestamp": "2026-01-01T10:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": "a", "name": "Edit", "input": {"file_path": "app.py", "old_string": "q", "new_string": "limiter.check(req)"}},
            {"type": "tool_use", "id": "b", "name": "Edit", "input": {"file_path": "app.py", "old_string": "q", "new_string": "vanished_line_xyz()"}}]}}]
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(e) for e in ev) + "\n")
        c = verify.verify(session.parse(p), self.repo)
        self.assertEqual(self.by(c, "files", "app.py").status, "stale")

    def test_prose_is_unverified_and_cli_runs(self):
        c = verify.verify(self.s, self.repo)
        self.assertTrue(all(x.status == "unverified" for x in c if x.section in ("decision", "failed", "next")))
        out = subprocess.run([sys.executable, "-m", "vhandoff", self.jl, "--repo", self.repo],
                             capture_output=True, text=True, cwd=os.path.join(os.path.dirname(__file__), ".."))
        self.assertEqual(out.returncode, 0)
        self.assertIn("# Handoff brief", out.stdout)


if __name__ == "__main__":
    unittest.main()


class EvalRegressions(unittest.TestCase):
    """Bugs found by eval/run_eval.py on a real sdist (click 8.1.7); see REPORT.md."""
    def E(self, new, old="", tool="Edit"):
        from vhandoff.model import Edit
        return Edit("f.py", tool, new, old_text=old)

    def test_short_edit_not_trusted_when_common(self):
        from vhandoff.verify import edit_state
        self.assertEqual(edit_state(self.E("False", "True"), "a = False\nb = False\n")[0], "weak")

    def test_reflowed_code_still_present(self):
        from vhandoff.verify import edit_state
        new = "result = helper(ctx, args, incomplete, long_name_one, long_name_two)\n"
        body = "result = helper(\n    ctx, args, incomplete, long_name_one, long_name_two\n)\n"
        self.assertEqual(edit_state(self.E(new), body)[0], "present")

    def test_superseded_edit_ignored(self):
        from vhandoff.verify import _superseded
        es = [self.E("class B:", "class A:"), self.E("class C:", "class B:")]
        self.assertTrue(_superseded(es, 0)); self.assertFalse(_superseded(es, 1))

    def test_rebase_absolute_session_path(self):
        from vhandoff.verify import _localize
        self.assertEqual(_localize("/nonexistent-repo", "/home/dev/x", "/home/dev/x/src/a.py"), "src/a.py")
