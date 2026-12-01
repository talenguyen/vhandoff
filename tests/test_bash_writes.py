import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vhandoff.verify import bash_writes


class BashWrites(unittest.TestCase):
    def test_heredoc_target_only(self):
        c = "cat > a.js <<'EOF'\nconst f = x => x > 1;\nconsole.log(1 >> 2)\nEOF"
        self.assertEqual(bash_writes(c), ["a.js"])

    def test_not_writes(self):
        for c in ["npm test 2>&1 | tail -5", "node x.js > /dev/null 2>&1", "echo 'a > b' && ls", "cmd >&2",
                  "git log -> x", "node -e \"if (a > b) {}\"", "ls | grep '=>'"]:
            self.assertEqual(bash_writes(c), [], c)

    def test_writes(self):
        self.assertEqual(bash_writes("echo hi >> log.txt"), ["log.txt"])
        self.assertEqual(bash_writes("echo hi | tee -a out.txt"), ["out.txt"])
        self.assertEqual(bash_writes("sed -i 's/a/b/' src/x.js"), ["src/x.js"])
        self.assertEqual(bash_writes("sed -i.bak -e 's/a/b/' f.txt && ls"), ["f.txt"])
        self.assertEqual(bash_writes('printf x > "my file.txt"'), ["my file.txt"])

    def test_two_heredocs_and_crash_safety(self):
        self.assertEqual(bash_writes("cat > a <<EOF\nx\nEOF\ncat > b <<EOF\ny > z\nEOF"), ["a", "b"])
        self.assertEqual(bash_writes(""), [])
        self.assertEqual(bash_writes("cat > a <<EOF\nunterminated > x"), ["a"])


if __name__ == "__main__":
    unittest.main()
