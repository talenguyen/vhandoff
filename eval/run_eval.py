"""Adversarial eval of vhandoff on a REAL PyPI sdist (click 8.1.7, BSD-3) turned into a git repo.

Scenarios and ground truth were written BEFORE any fix (see REPORT.md). Each scenario builds a session
(Claude Code JSONL shape) whose edits are really applied to the real click source, mutates the repo the way
a teammate / formatter / revert would, then lists expectations: (section, text-substring, allowed statuses).
A *wrong* verdict = a definite verdict (ok/stale/rerun) outside the allowed set.
An *unhelpful* verdict = 'unverified' where the truth was decidable and ok/stale was required.
A *missing* claim = expected line absent from the brief.

usage: python eval/run_eval.py [--sdist click.tar.gz] [-v]
"""
import argparse, io, json, os, shutil, subprocess, sys, tarfile, tempfile, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vhandoff import parsers, verify  # noqa: E402

URL = "https://files.pythonhosted.org/packages/96/d3/f04c7bfcf5c1862a2a5b845c6b2b360488cf47af55dfa79c98f6a6bf98b5/click-8.1.7.tar.gz"
SHA = "ca9853ad459e787e2192211578cc907e7594e294c7ccc834310722b41b9ca6de"
T = lambda m, d=18: f"2023-08-{d}T10:{m:02d}:00Z"   # session clock; session ends ~10:05 on the 18th
LATER = "2023-08-25T09:00:00Z"                      # teammate commits


def git(root, *a, date=None):
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    return subprocess.run(["git", "-C", root, "-c", "user.name=e", "-c", "user.email=e@e.x", *a],
                          check=True, capture_output=True, text=True, env=env).stdout


def fetch(sdist):
    if not sdist:
        sdist = os.path.join(tempfile.gettempdir(), "click-8.1.7.tar.gz")
        if not os.path.exists(sdist):
            urllib.request.urlretrieve(URL, sdist)
    import hashlib
    assert hashlib.sha256(open(sdist, "rb").read()).hexdigest() == SHA, "sdist checksum mismatch"
    return sdist


def fresh_repo(sdist, dest):
    with tarfile.open(sdist) as t:
        for m in t.getmembers():
            m.name = m.name.split("/", 1)[1] if "/" in m.name else ""
            if m.name:
                t.extract(m, dest)
    git(dest, "init", "-q", "--template=")
    git(dest, "add", "-A")
    git(dest, "commit", "-qm", "click 8.1.7 sdist import", date="2023-08-17T12:00:00Z")


# ---- tiny helpers -------------------------------------------------------------------------------------
def rd(root, p): return open(os.path.join(root, p), encoding="utf-8").read()
def wr(root, p, t):
    os.makedirs(os.path.dirname(os.path.join(root, p)) or root, exist_ok=True)
    open(os.path.join(root, p), "w", encoding="utf-8", newline="").write(t)
def commit(root, msg, date): git(root, "add", "-A"); git(root, "commit", "-qm", msg, date=date)


def apply_edit(root, p, old, new, cwd_prefix=None):
    """Really edit the file; return the Claude-style Edit tool_use input."""
    src = rd(root, p)
    assert old in src, (p, old)
    wr(root, p, src.replace(old, new, 1))
    return {"file_path": (cwd_prefix + "/" + p) if cwd_prefix else p, "old_string": old, "new_string": new}


class Sess:
    def __init__(self, goal): self.ev = [{"type": "user", "timestamp": T(0), "cwd": "/home/dev/click",
                                          "message": {"role": "user", "content": goal}}]; self.n = 0
    def tool(self, name, inp, minute, out=None, err=False):
        self.n += 1; i = f"t{self.n}"
        self.ev.append({"type": "assistant", "timestamp": T(minute), "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": i, "name": name, "input": inp}]}})
        if out is not None:
            self.ev.append({"type": "user", "timestamp": T(minute), "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": i, "content": out, "is_error": err}]}})
    def text(self, t, minute):
        self.ev.append({"type": "assistant", "timestamp": T(minute), "message": {"role": "assistant",
                        "content": [{"type": "text", "text": t}]}})
    def save(self, path):
        with open(path, "w") as f:
            for e in self.ev: f.write(json.dumps(e) + "\n")

ANY = {"ok", "stale", "rerun", "unverified"}
# ---- scenarios -----------------------------------------------------------------------------------------
# each returns list of expectations (section, substring, allowed_statuses, truth note)

def s01_faithful_commit(root, s):
    "Real 2-line edit in utils.py, committed by the session, untouched afterwards -> ok"
    e = apply_edit(root, "src/click/utils.py", "    if message is not None and not isinstance(message, (str, bytes, bytearray)):\n        out: t.Optional[t.Union[str, bytes]] = str(message)",
                   "    if message is not None and not isinstance(message, (str, bytes, bytearray)):\n        out: t.Optional[t.Union[str, bytes]] = repr(message)")
    s.tool("Edit", e, 1); s.tool("Bash", {"command": "git commit -am 'echo: use repr'"}, 2, "ok")
    commit(root, "echo: use repr", T(3))
    return [("files", "src/click/utils.py", {"ok"})]

def s02_reverted_later(root, s):
    "Session edits exceptions.py; a teammate reverts it with git revert -> stale (+ drift)"
    old = '        return self.message\n'
    e = apply_edit(root, "src/click/exceptions.py", old, "        return self.message.strip()\n")
    s.tool("Edit", e, 1); commit(root, "strip messages", T(2))
    git(root, "revert", "--no-edit", "HEAD", date=LATER)
    return [("files", "src/click/exceptions.py", {"stale"}), ("drift", "commit(s) landed", {"stale"})]

def s03_tiny_edit_value_reverted(root, s):
    "Tiny edit nl: True -> False in echo(); teammate flips it back. 'False' appears all over the file -> truth: stale"
    e = apply_edit(root, "src/click/utils.py", "    nl: bool = True,\n    err: bool = False,", "    nl: bool = False,\n    err: bool = False,")
    # real session would send a small unique-ish snippet; Claude Code often sends just the changed token
    e = {**e, "old_string": "True", "new_string": "False"}
    s.tool("Edit", e, 1); commit(root, "echo nl False", T(2))
    wr(root, "src/click/utils.py", rd(root, "src/click/utils.py").replace("    nl: bool = False,\n    err: bool = False,", "    nl: bool = True,\n    err: bool = False,", 1))
    commit(root, "teammate: restore nl default", LATER)
    return [("files", "src/click/utils.py", {"stale", "unverified"})]

def s04_formatter_reflow(root, s):
    "Edit adds a long call; a formatter later re-wraps it over several lines (same code) -> truth: still done (ok/unverified, never stale)"
    new = "    result = shell_complete_helper(ctx, args, incomplete, some_long_argument_name, another_long_argument)\n"
    src = rd(root, "src/click/shell_completion.py")
    anchor = "def _is_incomplete_argument"
    e = apply_edit(root, "src/click/shell_completion.py", anchor, new + "\n" + anchor)
    s.tool("Edit", e, 1); commit(root, "helper call", T(2))
    wr(root, "src/click/shell_completion.py", rd(root, "src/click/shell_completion.py").replace(new,
       "    result = shell_complete_helper(\n        ctx, args, incomplete, some_long_argument_name, another_long_argument\n    )\n"))
    commit(root, "black", LATER)
    return [("files", "src/click/shell_completion.py", {"ok", "unverified"})]

def s05_file_renamed(root, s):
    "Session edits formatting.py; a teammate git-mv's it to fmt.py -> truth: the edit survives under a new name. Allowed: stale (file gone) with a clear reason; ok only if rename followed"
    e = apply_edit(root, "src/click/formatting.py", "def measure_table(", "def measure_table_v2(")
    s.tool("Edit", e, 1); commit(root, "rename measure", T(2))
    git(root, "mv", "src/click/formatting.py", "src/click/fmt.py"); commit(root, "teammate: move", LATER)
    return [("files", "src/click/formatting.py", {"stale", "ok"})]

def s06_edit_chain(root, s):
    "Two edits on one line: A->B, then B->C. Final state has C only. Truth: ok (edit 1 was superseded by the session itself)"
    e1 = apply_edit(root, "src/click/types.py", "class ParamType:", "class ParamTypeBase:")
    e2 = apply_edit(root, "src/click/types.py", "class ParamTypeBase:", "class AbstractParamType:")
    s.tool("Edit", e1, 1); s.tool("Edit", e2, 2); commit(root, "rename ParamType", T(3))
    return [("files", "src/click/types.py", {"ok"})]

def s07_delete_restored(root, s):
    "Session deletes tests/test_utils.py via Bash rm; teammate restores it. Bash rm isn't a recorded edit -> allowed: absent or stale; must NOT say ok-deleted"
    s.tool("Bash", {"command": "rm tests/test_utils.py"}, 1, "")
    git(root, "rm", "-q", "tests/test_utils.py"); commit(root, "drop tests", T(2))
    git(root, "revert", "--no-edit", "HEAD", date=LATER)
    return [("drift", "commit(s) landed", {"stale"})]

def s08_write_then_mangled(root, s):
    "Session Writes a new 12-line module; teammate deletes 10 of the lines -> stale"
    body = "".join(f"def helper_{i}(x):\n    return x + {i}\n" for i in range(6))
    s.tool("Write", {"file_path": "src/click/helpers_extra.py", "content": body}, 1)
    wr(root, "src/click/helpers_extra.py", body); commit(root, "add helpers", T(2))
    wr(root, "src/click/helpers_extra.py", "def helper_0(x):\n    return x + 0\n"); commit(root, "trim", LATER)
    return [("files", "src/click/helpers_extra.py", {"stale"})]

def s09_write_small_tweak(root, s):
    "Session Writes a new module; teammate changes ONE constant -> truth: still the session's work (ok)"
    body = "".join(f"def helper_{i}(x):\n    return x + {i}\n" for i in range(10))
    s.tool("Write", {"file_path": "src/click/helpers_extra.py", "content": body}, 1)
    wr(root, "src/click/helpers_extra.py", body); commit(root, "add helpers", T(2))
    wr(root, "src/click/helpers_extra.py", body.replace("x + 3", "x + 33")); commit(root, "tweak", LATER)
    return [("files", "src/click/helpers_extra.py", {"ok"})]

def s10_failed_then_fixed(root, s):
    "pytest failed in session; a teammate later fixed it. Never trust old output -> rerun"
    s.tool("Bash", {"command": "pytest tests/test_utils.py -q"}, 1, "FAILED tests/test_utils.py::test_echo - AssertionError\nExit code 1", True)
    return [("failing", "pytest tests/test_utils.py", {"rerun"})]

def s11_failed_then_passed_in_session(root, s):
    "pytest failed, then the same command passed later in the SAME session -> must not be listed as failing"
    s.tool("Bash", {"command": "pytest -q"}, 1, "1 failed\nExit code 1", True)
    s.tool("Bash", {"command": "pytest -q"}, 2, "280 passed", False)
    return [("failing", "pytest -q", set())]   # empty set = must be absent

def s12_todo_doc_exists_but_pending(root, s):
    "Pending TODO 'Document echo err= in docs/api.rst'; docs/api.rst exists and has no TODO word -> truth: still pending, cannot be verified. 'stale: probably done' is a WRONG verdict"
    s.tool("TodoWrite", {"todos": [{"content": "Document the new err= behaviour in docs/api.rst", "status": "pending"}]}, 1)
    return [("todos", "docs/api.rst", {"unverified", "ok"})]

def s13_todo_marker_still_there(root, s):
    "Pending TODO 'Fix the TODO in src/click/_termui_impl.py' ; marker is still there -> ok"
    s.tool("TodoWrite", {"todos": [{"content": "Fix the TODO in src/click/_termui_impl.py about generators", "status": "in_progress"}]}, 1)
    return [("todos", "_termui_impl.py", {"ok"})]

def s14_todo_create_file_exists(root, s):
    "Pending 'Create docs/handoff.md'; a teammate already created it -> truth: done -> must not say ok (still pending)"
    s.tool("TodoWrite", {"todos": [{"content": "Create docs/handoff.md", "status": "pending"}]}, 1)
    wr(root, "docs/handoff.md", "# handoff\n"); commit(root, "teammate: docs", LATER)
    return [("todos", "docs/handoff.md", {"stale", "unverified"})]

def s15_absolute_paths_other_checkout(root, s):
    "Claude Code stores ABSOLUTE paths (/home/dev/click/...); repo is now cloned elsewhere. Edit present -> truth: ok"
    e = apply_edit(root, "src/click/globals.py", "def get_current_context(", "def get_current_context_v2(", cwd_prefix="/home/dev/click")
    s.tool("Edit", e, 1); commit(root, "v2", T(2))
    return [("files", "globals.py", {"ok"})]

def s16_own_commit_odd_message(root, s):
    "Session commits via heredoc message at the very end; commit time 10:04 inside grace -> no drift line"
    e = apply_edit(root, "src/click/globals.py", "def resolve_color_default(", "def resolve_color_default_x(")
    s.tool("Edit", e, 1)
    s.tool("Bash", {"command": "git commit -am \"$(cat <<'EOF'\nrename color default\n\nlong body\nEOF\n)\""}, 4, "ok")
    commit(root, "rename color default", T(4))
    return [("drift", "commit(s) landed", set())]

def s17_dirty_foreign(root, s):
    "Teammate leaves uncommitted changes in 2 files, one with a space in the name, one renamed (staged) -> all listed under drift, none mangled"
    e = apply_edit(root, "src/click/globals.py", "def get_current_context(", "def get_current_ctx(")
    s.tool("Edit", e, 1); commit(root, "x", T(2))
    wr(root, "notes today.txt", "scratch\n")
    git(root, "mv", "src/click/parser.py", "src/click/parser2.py")
    return [("drift", "notes today.txt", {"stale"}), ("drift", "parser2.py", {"stale"})]

def s18_edit_old_text_back(root, s):
    "Replacement 'X -> Y' where Y is short & the file later reverts to X but Y occurs elsewhere: Edit to 'return None' (11 chars) in one fn, reverted; 'return None' occurs many times -> truth stale/unverified, never ok"
    src = rd(root, "src/click/utils.py")
    i = src.index("def make_str(")
    j = src.index("return value", i)
    old = "return value"
    e = {"file_path": "src/click/utils.py", "old_string": old, "new_string": "return None"}
    s.tool("Edit", e, 1)
    wr(root, "src/click/utils.py", src)   # session's edit reverted (file unchanged: 'return None' elsewhere remains)
    return [("files", "src/click/utils.py", {"stale", "unverified"})]


# ---- HOLD-OUT batch: written AFTER the first round of fixes, to check we did not just overfit s01-s18 ----
def s19_unrelated_teammate_edit(root, s):
    "Session edit stays; a teammate edits OTHER lines of the same file and commits -> ok (+ drift commit)"
    e = apply_edit(root, "src/click/globals.py", "def get_current_context(", "def get_current_context_v3(")
    s.tool("Edit", e, 1); commit(root, "v3", T(2))
    wr(root, "src/click/globals.py", rd(root, "src/click/globals.py").replace("def pop_context(", "def pop_context_x(")); commit(root, "mate", LATER)
    return [("files", "src/click/globals.py", {"ok"}), ("drift", "commit(s) landed", {"stale"})]

def s20_crlf_and_reindent(root, s):
    "Multi-line edit; later the file is converted to CRLF and re-indented from 4 to 2 spaces -> same code (ok/unverified, never stale)"
    new = "def handoff_demo(a, b):\n    total = a + b\n    return total * 2  # the answer\n\n\n"
    e = apply_edit(root, "src/click/globals.py", "def get_current_context(", new + "def get_current_context(")
    s.tool("Edit", e, 1); commit(root, "demo", T(2))
    body = rd(root, "src/click/globals.py").replace("\n    ", "\n  ").replace("\n", "\r\n")
    wr(root, "src/click/globals.py", body); commit(root, "crlf", LATER)
    return [("files", "src/click/globals.py", {"ok", "unverified"})]

def s21_file_deleted_later(root, s):
    "Session edits parser.py; a teammate git rm's the file -> stale"
    e = apply_edit(root, "src/click/parser.py", "class OptionParser:", "class OptionParserX:")
    s.tool("Edit", e, 1); commit(root, "x", T(2))
    git(root, "rm", "-q", "src/click/parser.py"); commit(root, "rm", LATER)
    return [("files", "src/click/parser.py", {"stale"})]

def s22_rename_back(root, s):
    "Session renames identifier to a short unique name 'get_ctx_v9'; teammate renames it back -> stale/unverified, not ok"
    e = apply_edit(root, "src/click/globals.py", "def get_current_context(", "def get_ctx_v9(")
    s.tool("Edit", e, 1); commit(root, "ren", T(2))
    wr(root, "src/click/globals.py", rd(root, "src/click/globals.py").replace("def get_ctx_v9(", "def get_current_context(")); commit(root, "back", LATER)
    return [("files", "src/click/globals.py", {"stale", "unverified"})]

def s23_deletion_restored(root, s):
    "Session deletes a whole function (new_string empty); a teammate restores it -> stale"
    src = rd(root, "src/click/globals.py"); i = src.index("def push_context("); j = src.index("def pop_context(")
    old = src[i:j]
    e = apply_edit(root, "src/click/globals.py", old, "")
    s.tool("Edit", e, 1); commit(root, "del", T(2))
    wr(root, "src/click/globals.py", src); commit(root, "restore", LATER)
    return [("files", "src/click/globals.py", {"stale"})]

def s24_deletion_holds(root, s):
    "Session deletes a whole function; still deleted -> ok"
    src = rd(root, "src/click/globals.py"); i = src.index("def push_context("); j = src.index("def pop_context(")
    e = apply_edit(root, "src/click/globals.py", src[i:j], "")
    s.tool("Edit", e, 1); commit(root, "del", T(2))
    return [("files", "src/click/globals.py", {"ok"})]

def s25_edit_then_self_revert(root, s):
    "Session edits then reverts its own edit (edit 2 puts the original text back) -> no net change: ok or unverified, never stale"
    e1 = apply_edit(root, "src/click/globals.py", "def get_current_context(", "def get_current_context_tmp(")
    e2 = apply_edit(root, "src/click/globals.py", "def get_current_context_tmp(", "def get_current_context(")
    s.tool("Edit", e1, 1); s.tool("Edit", e2, 2)
    return [("files", "src/click/globals.py", {"ok", "unverified"})]

def s26_failed_cmd_then_other_cmd_ok(root, s):
    "make test failed; later 'pytest -q' passed (different command) -> still rerun (we cannot know they are equivalent)"
    s.tool("Bash", {"command": "make test"}, 1, "make: *** [test] Error 1\nExit code 2", True)
    s.tool("Bash", {"command": "pytest -q"}, 2, "280 passed", False)
    return [("failing", "make test", {"rerun"})]

SCENARIOS = [v for k, v in sorted(globals().items()) if k.startswith("s") and k[1:3].isdigit()]


def run(sdist, verbose=False):
    rows = []
    for sc in SCENARIOS:
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "click"); os.makedirs(repo)
            fresh_repo(sdist, repo)
            s = Sess(sc.__doc__)
            exp = sc(repo, s)
            sp = os.path.join(d, "s.jsonl"); s.save(sp)
            sess = parsers.parse(sp, "claude")
            claims = verify.verify(sess, repo)
            for sec, sub, allowed in exp:
                hit = [c for c in claims if c.section == sec and sub in c.text]
                if not allowed:
                    r = ("PASS", "") if not hit else ("WRONG", f"should be absent, got {hit[0].status}: {hit[0].text[:60]}")
                elif not hit:
                    r = ("MISSING", "no claim for " + sub)
                else:
                    st = hit[0].status
                    if st in allowed: r = ("PASS", st)
                    elif st == "unverified": r = ("UNHELPFUL", f"unverified, wanted {sorted(allowed)}")
                    else: r = ("WRONG", f"{st} ({hit[0].why[:70]}), wanted {sorted(allowed)}")
                rows.append((sc.__name__, sc.__doc__.split(" -> ")[0][:70], *r))
            if verbose:
                for c in claims: print("   ", sc.__name__, c.section, c.status, c.text[:70], "|", c.why[:60])
    return rows


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--sdist"); ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    rows = run(fetch(a.sdist), a.v)
    for n, doc, res, note in rows:
        print(f"{res:9} {n:38} {note}")
    tot = len(rows); c = lambda k: sum(r[2] == k for r in rows)
    print(f"\n{tot} checks: {c('PASS')} pass, {c('WRONG')} WRONG, {c('UNHELPFUL')} unhelpful, {c('MISSING')} missing")
    print(f"wrong-verdict rate: {c('WRONG')/tot:.0%}   (wrong+missing+unhelpful: {(tot-c('PASS'))/tot:.0%})")
    return 0 if c("WRONG") + c("MISSING") == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
