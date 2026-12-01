import json
import os
import tempfile
import unittest

from vhandoff.model import Edit
from vhandoff.parsers import claude
from vhandoff.verify import edit_state


class ReplaceAll(unittest.TestCase):
    def E(self, **kw):
        return Edit("f.js", "Edit", "inFlight", old_text="activeCount", replace_all=True, **kw)

    def test_partial_revert_is_gone(self):
        state, why = edit_state(self.E(), "let inFlight = 0;\nlet activeCount = 1;\n")
        self.assertEqual(state, "gone")
        self.assertIn("1 occurrence", why)

    def test_full_replace_not_flagged_by_old_text(self):
        self.assertNotEqual(edit_state(self.E(), "let inFlight = 0;\ninFlight++;\n")[0], "gone")

    def test_superstring_of_old_is_not_a_leftover(self):
        self.assertNotEqual(edit_state(self.E(), "let inFlight = 0; const activeCountMax = 3;\n")[0], "gone")

    def test_single_edit_without_replace_all_unchanged(self):
        e = Edit("f.js", "Edit", "inFlight", old_text="activeCount")
        self.assertNotEqual(edit_state(e, "inFlight\nactiveCount\n")[0], "gone")


class Symlinked(unittest.TestCase):
    def test_path_through_symlink_is_inside_repo(self):
        from vhandoff.verify import _rel
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(d, "real"); os.mkdir(real)
            link = os.path.join(d, "link"); os.symlink(real, link)
            self.assertEqual(_rel(real, os.path.join(link, "a.py")), "a.py")
            self.assertTrue(_rel(real, "/etc/hosts").startswith("/"))


class KnownRecords(unittest.TestCase):
    def test_known_record_types_not_counted_as_skipped(self):
        recs = [{"type": t} for t in ("rate_limit_event", "tool_progress", "result")] + [{"type": "brand_new_thing"}]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            with open(p, "w") as f:
                f.write("\n".join(json.dumps(r) for r in recs))
            self.assertEqual(claude.parse(p).skipped, 1)

    def test_parser_reads_replace_all_flag(self):
        ev = {"type": "assistant", "uuid": "u1", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Edit",
              "input": {"file_path": "a.js", "old_string": "x1", "new_string": "y1", "replace_all": True}}]}}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps(ev))
            self.assertTrue(claude.parse(p).edits[0].replace_all)


if __name__ == "__main__":
    unittest.main()
