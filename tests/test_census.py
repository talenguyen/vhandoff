import io, json, os, tempfile, unittest, contextlib
from vhandoff import cli
from vhandoff.parsers import claude
from vhandoff.model import label

KNOWN = [
    {"type": "queue-operation", "operation": "enqueue"},
    {"type": "ai-title", "aiTitle": "SECRET TITLE"},
    {"type": "custom-title", "customTitle": "SECRET"},
    {"type": "agent-setting", "agentSetting": "x"},
    {"type": "pr-link", "prUrl": "https://secret/pr/1"},
    {"type": "cost-state"},
    {"type": "summary", "summary": "s"},
    {"type": "last-prompt"}, {"type": "permission-mode"}, {"type": "agent-name"}, {"type": "file-history-snapshot"},
    {"type": "attachment", "attachment": {"type": "hook_success"}},
    {"type": "attachment", "attachment": {"type": "queued_command"}},
    {"type": "progress", "data": {"type": "agent_progress"}},
    {"type": "system", "subtype": "stop_hook_summary"},
    {"type": "system", "subtype": "compact_boundary"},
]
USERS = [
    {"type": "user", "uuid": "a", "isMeta": True, "message": {"content": "meta SECRET"}},
    {"type": "user", "uuid": "b", "isCompactSummary": True, "message": {"content": "compact SECRET"}},
    {"type": "user", "uuid": "c", "message": {"content": "Fix a.py"}},
]


def write(recs, extra=""):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "s.jsonl")
    with open(p, "w") as f:
        f.write("\n".join(json.dumps(r) for r in recs) + "\n" + extra)
    return p


class Census(unittest.TestCase):
    def test_current_format_types_are_known(self):
        s = claude.parse(write(KNOWN + USERS))
        self.assertEqual(s.skipped, 0)
        self.assertEqual(s.unknown, {})
        self.assertEqual(s.goal, "Fix a.py")          # meta and compact summary never become the goal
        self.assertEqual(s.types["attachment/hook_success"], 1)
        self.assertEqual(s.types["user/meta"], 1)
        self.assertEqual(s.types["user/compact_summary"], 1)
        self.assertEqual(s.types["system/compact_boundary"], 1)

    def test_unknown_types_are_counted_by_name(self):
        s = claude.parse(write([{"type": "brand_new"}, {"type": "brand_new"}, {"type": "other-new"}, {"nothing": 1}]))
        self.assertEqual(s.skipped, 4)
        self.assertEqual(s.unknown["brand_new"], 2)
        self.assertEqual(s.unknown["no-type"], 1)

    def test_torn_and_non_object_lines_counted(self):
        s = claude.parse(write(USERS, extra='[1,2]\n{"type": "user", "mess'))
        self.assertEqual((s.lines["total"], s.lines["torn"], s.lines["non_object"]), (5, 1, 1))

    def test_label_never_carries_content(self):
        self.assertEqual(label("attachment", "hook_success"), "attachment/hook_success")
        self.assertEqual(label("system", "Run rm -rf /home/me/secret project"), "system/?")
        self.assertEqual(label("x" * 80), "?")

    def test_cli_census_prints_counts_only(self):
        recs = KNOWN + USERS + [{"type": "weird type with SECRET words"}]
        p = write(recs)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main([p, "--census"]), 0)
        text = out.getvalue()
        self.assertNotIn("SECRET", text)
        self.assertNotIn("secret", text)
        self.assertIn("ai-title: 1", text)
        self.assertIn("unknown types: 1 records", text)
        self.assertEqual(err.getvalue(), "")

    def test_warning_is_a_counted_summary(self):
        p = write(USERS + [{"type": "brand_new"}])
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            cli.main([p, "--repo", tempfile.mkdtemp()])
        self.assertIn("1 of 4 records", err.getvalue())
        self.assertIn("brand_new x1", err.getvalue())

    def test_no_warning_when_all_known(self):
        p = write(KNOWN + USERS)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            cli.main([p, "--repo", tempfile.mkdtemp()])
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
