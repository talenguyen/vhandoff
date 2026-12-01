"""Regressions found by running vhandoff on real agent transcripts (dogfooding, 2026-11-30)."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vhandoff import parsers
from vhandoff.model import short_cmd, exit_failed_head


def _session(results):
    ev = []
    for i, (cmd, out, err) in enumerate(results):
        ev.append({"type": "assistant", "uuid": f"a{i}", "timestamp": "2026-01-01T00:00:00Z", "cwd": "/w",
                   "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd}}]}})
        ev.append({"type": "user", "uuid": f"u{i}", "timestamp": "2026-01-01T00:00:01Z", "cwd": "/w",
                   "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": out, "is_error": err}]}})
    d = tempfile.mkdtemp(); p = os.path.join(d, "s.jsonl")
    open(p, "w").write("\n".join(json.dumps(e) for e in ev))
    return parsers.parse(p)


class Dogfood(unittest.TestCase):
    def test_source_code_mentioning_exit_code_is_not_a_failure(self):
        s = _session([("cat model.py", 'x = re.compile(r"exit code[:\\s]+(\\d+)")\nExit code 1 is failure', False),
                      ("pytest", "Ran 3 tests\nexit status 0\nOK", False)])
        self.assertEqual([c.failed for c in s.commands], [False, False])

    def test_real_failures_still_flagged(self):
        s = _session([("false", "Exit code 1\nboom", True), ("x", "Exit code 2\nboom", False)])
        self.assertEqual([c.failed for c in s.commands], [True, True])
        self.assertIsNone(exit_failed_head("fine"))

    def test_heredoc_command_is_shortened(self):
        c = "cat > a.py <<'EOF'\n" + "x = 1\n" * 50 + "EOF"
        self.assertEqual(short_cmd(c), "cat > a.py <<'EOF' (+51 more lines)")
        self.assertTrue(short_cmd("a" * 500).startswith("a" * 160 + "…"))


if __name__ == "__main__":
    unittest.main()
