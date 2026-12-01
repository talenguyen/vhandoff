"""Second adversarial eval of vhandoff: a REAL npm tarball (p-limit 7.3.3, MIT, sindresorhus) as a git repo.

Tests JS/TS-specific shapes: tab indentation, package.json scripts/versions, .d.ts edits, `npm test`/`npm install`
failures, ESM source. Scenarios + expected verdicts were written BEFORE running (see REPORT.md); the hold-out
batch (h*) was written after the first round of fixes.

usage: python eval/run_eval_js.py [--tgz p-limit.tgz] [-v]
"""
import argparse, base64, hashlib, os, sys, tempfile, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import run_eval as R  # noqa: E402  (helpers: git, rd, wr, commit, apply_edit, Sess, T, LATER)
from run_eval import git, rd, wr, commit, apply_edit, Sess, T, LATER  # noqa: E402
from vhandoff import parsers, verify  # noqa: E402

URL = "https://registry.npmjs.org/p-limit/-/p-limit-7.3.3.tgz"
INTEGRITY = "SKgVvDU5TNIxQ4r30U75BNLC6a+6GOEjngrk/ysM5+Zu3oJuk1SC5ApzIzY/7PjCEjoVPMWJ0zho/4QUiEB7TQ=="  # sha512, from registry
JS, DTS, PKG = "index.js", "index.d.ts", "package.json"
CWD = "/home/dev/p-limit"


def fetch(tgz):
    if not tgz:
        tgz = os.path.join(tempfile.gettempdir(), "p-limit-7.3.3.tgz")
        if not os.path.exists(tgz):
            urllib.request.urlretrieve(URL, tgz)
    got = base64.b64encode(hashlib.sha512(open(tgz, "rb").read()).digest()).decode()
    assert got == INTEGRITY, "tarball integrity mismatch"
    return tgz


def sub(root, p, a, b):
    src = rd(root, p); assert a in src, (p, a); wr(root, p, src.replace(a, b, 1))

# ---- round 1 (written before any run) ---------------------------------------------------------------
def j01_tabbed_multiline_edit(root, s):
    "Multi-line, tab-indented edit in index.js, committed by the session, untouched -> ok"
    e = apply_edit(root, JS, "\tconst queue = new Queue();\n\tlet activeCount = 0;\n", "\tconst queue = new Queue();\n\tlet activeCount = 0;\n\tlet totalRuns = 0;\n")
    s.tool("Edit", e, 1); commit(root, "count runs", T(2))
    return [("files", JS, {"ok"})]

def j02_version_bump_then_other_bump(root, s):
    "Session bumps package.json version 7.3.3 -> 7.4.0 (tiny snippet); teammate later bumps to 7.4.1 -> stale or unverified, never ok"
    e = {"file_path": PKG, "old_string": '"version": "7.3.3"', "new_string": '"version": "7.4.0"'}
    sub(root, PKG, '"version": "7.3.3"', '"version": "7.4.0"'); s.tool("Edit", e, 1); commit(root, "bump", T(2))
    sub(root, PKG, '"version": "7.4.0"', '"version": "7.4.1"'); commit(root, "mate bump", LATER)
    return [("files", PKG, {"stale", "unverified"})]

def j03_script_reverted(root, s):
    "Session changes the test script 'xo && ava && tsd' -> 'ava && tsd'; teammate restores it -> stale"
    e = apply_edit(root, PKG, '"test": "xo && ava && tsd"', '"test": "ava && tsd"')
    s.tool("Edit", e, 1); commit(root, "drop xo", T(2))
    sub(root, PKG, '"test": "ava && tsd"', '"test": "xo && ava && tsd"'); commit(root, "restore lint", LATER)
    return [("files", PKG, {"stale"})]

def j04_dts_overload_present(root, s):
    "Session appends a declaration to index.d.ts; it stays -> ok"
    src = rd(root, DTS)
    new = "\nexport function limitAll<T>(tasks: Array<() => Promise<T>>, concurrency: number): Promise<T[]>;\n"
    s.tool("Write", {"file_path": DTS, "content": src + new}, 1)
    wr(root, DTS, src + new); commit(root, "types", T(2))
    return [("files", DTS, {"ok"})]

def j05_npm_test_failed(root, s):
    "npm test failed in session (ava output); a teammate may have fixed it -> rerun"
    s.tool("Bash", {"command": "npm test"}, 1, "> p-limit@7.3.3 test\n> xo && ava && tsd\n\n  1 test failed\nnpm ERR! Test failed.\nExit code 1", True)
    return [("failing", "npm test", {"rerun"})]

def j06_npm_test_failed_then_passed(root, s):
    "npm test failed, then the same command passed later in the session -> must be absent"
    s.tool("Bash", {"command": "npm test"}, 1, "1 test failed\nExit code 1", True)
    s.tool("Bash", {"command": "npm test"}, 2, "12 tests passed", False)
    return [("failing", "npm test", set())]

def j07_tabs_to_spaces(root, s):
    "Tab-indented multi-line edit; formatter later converts all tabs to 2 spaces -> same code (ok/unverified, never stale)"
    e = apply_edit(root, JS, "\tconst queue = new Queue();\n\tlet activeCount = 0;\n", "\tconst queue = new Queue();\n\tlet activeCount = 0;\n\tlet totalRuns = 0;\n")
    s.tool("Edit", e, 1); commit(root, "count runs", T(2))
    wr(root, JS, rd(root, JS).replace("\t", "  ")); commit(root, "prettier", LATER)
    return [("files", JS, {"ok", "unverified"})]

def j08_new_test_file_deleted(root, s):
    "Session Writes test.js (12 lines); teammate deletes the file -> stale"
    body = "import test from 'ava';\nimport pLimit from './index.js';\n\n" + "".join(f"test('case {i}', t => {{\n\tt.is(pLimit(1).concurrency, 1);\n}});\n" for i in range(3))
    s.tool("Write", {"file_path": "test.js", "content": body}, 1); wr(root, "test.js", body); commit(root, "tests", T(2))
    git(root, "rm", "-q", "test.js"); commit(root, "rm tests", LATER)
    return [("files", "test.js", {"stale"})]

def j09_revert_commit(root, s):
    "Session edits an error message; teammate git-reverts the commit -> stale (+ drift)"
    e = apply_edit(root, JS, "Expected `concurrency` to be a number from 1 and up", "Expected `concurrency` to be a positive integer or Infinity")
    s.tool("Edit", e, 1); commit(root, "msg", T(2)); git(root, "revert", "--no-edit", "HEAD", date=LATER)
    return [("files", JS, {"stale"}), ("drift", "commit(s) landed", {"stale"})]

def j10_todo_add_test_missing_file(root, s):
    "Pending TODO 'Add a rejectOnClear test to test.js'; test.js does not exist in the tarball -> truth: still pending (ok/unverified), never 'probably done'"
    s.tool("TodoWrite", {"todos": [{"content": "Add a rejectOnClear test to test.js", "status": "pending"}]}, 1)
    return [("todos", "test.js", {"ok", "unverified"})]

def j11_todo_package_json_pending(root, s):
    "Pending 'Update the engines field in package.json to node >=22'; package.json exists, has no TODO -> unverified/ok, never 'probably done'"
    s.tool("TodoWrite", {"todos": [{"content": "Update the engines field in package.json to node >=22", "status": "pending"}]}, 1)
    return [("todos", "package.json", {"ok", "unverified"})]

def j12_npm_install_failed(root, s):
    "npm install failed with ERESOLVE -> rerun"
    s.tool("Bash", {"command": "npm install --no-audit"}, 1, "npm ERR! code ERESOLVE\nnpm ERR! Could not resolve dependency\nExit code 1", True)
    return [("failing", "npm install", {"rerun"})]

def j13_cat_source_not_failure(root, s):
    "`cat index.js` succeeded; its output contains 'throw new TypeError' and 'Error' -> must NOT be listed as failing"
    s.tool("Bash", {"command": "cat index.js"}, 1, rd(root, JS), False)
    s.tool("Bash", {"command": "npm test 2>&1 | tail -5"}, 2, "ok 12 tests\nError: expected no error (this is a test name)\n", False)
    return [("failing", "cat index.js", set()), ("failing", "npm test", set())]

def j14_absolute_other_checkout(root, s):
    "Absolute path from another checkout (/home/dev/p-limit/index.js); edit present -> ok"
    e = apply_edit(root, JS, "function validateConcurrency(", "function validateConcurrencyX(", cwd_prefix=CWD)
    s.tool("Edit", e, 1); commit(root, "x", T(2))
    return [("files", "index.js", {"ok"})]

def j15_backtick_unicode_edit(root, s):
    "Edit with backticks + unicode in new text (…, é); stays -> ok"
    e = apply_edit(root, JS, "// Process the next queued function if we're under the concurrency limit", "// Process the next queued function — `concurrency` limit permitting (é)")
    s.tool("Edit", e, 1); commit(root, "comment", T(2))
    return [("files", JS, {"ok"})]

def j16_dirty_package_lock(root, s):
    "Teammate leaves untracked package-lock.json and modified package.json -> both listed under drift"
    e = apply_edit(root, JS, "function validateConcurrency(", "function validateConcurrencyY(")
    s.tool("Edit", e, 1); commit(root, "y", T(2))
    wr(root, "package-lock.json", "{}\n"); sub(root, PKG, '"sideEffects": false', '"sideEffects": true')
    return [("drift", "package-lock.json", {"stale"}), ("drift", "package.json", {"stale"})]

ROUND1 = [j01_tabbed_multiline_edit, j02_version_bump_then_other_bump, j03_script_reverted, j04_dts_overload_present,
          j05_npm_test_failed, j06_npm_test_failed_then_passed, j07_tabs_to_spaces, j08_new_test_file_deleted,
          j09_revert_commit, j10_todo_add_test_missing_file, j11_todo_package_json_pending, j12_npm_install_failed,
          j13_cat_source_not_failure, j14_absolute_other_checkout, j15_backtick_unicode_edit, j16_dirty_package_lock]

# ---- round 1b: harder, still written before any fix ------------------------------------------------
def j17_tiny_bool_flip_reverted(root, s):
    "Tiny edit 'false' -> 'true' (rejectOnClear default); teammate flips it back; both tokens occur all over -> stale/unverified, never ok"
    e = {"file_path": JS, "old_string": "rejectOnClear = false}", "new_string": "rejectOnClear = true}"}
    sub(root, JS, "rejectOnClear = false}", "rejectOnClear = true}"); s.tool("Edit", e, 1); commit(root, "default true", T(2))
    sub(root, JS, "rejectOnClear = true}", "rejectOnClear = false}"); commit(root, "mate", LATER)
    return [("files", JS, {"stale", "unverified"})]

def j20_jsdoc_reindent(root, s):
    "Multi-line JSDoc edit in index.d.ts; later a formatter changes the ' * ' comment alignment (one extra space) -> same text: ok/unverified, never stale"
    src = rd(root, DTS); i = src.index("/**")
    new = "/**\n * Added doc line one.\n * Added doc line two.\n */\n"
    e = apply_edit(root, DTS, src[i:i+3], new + "/**")
    s.tool("Edit", e, 1); commit(root, "docs", T(2))
    wr(root, DTS, rd(root, DTS).replace(" * Added doc", "  * Added doc")); commit(root, "fmt", LATER)
    return [("files", DTS, {"ok", "unverified"})]

def j21_package_json_reformatted(root, s):
    "Session adds a keyword line to package.json; later `npm pkg fix`-style reformat re-indents the whole file with 2 spaces -> ok/unverified, never stale"
    e = apply_edit(root, PKG, '\t\t"bluebird"\n', '\t\t"bluebird",\n\t\t"handoff"\n')
    s.tool("Edit", e, 1); commit(root, "kw", T(2))
    wr(root, PKG, rd(root, PKG).replace("\t", "  ")); commit(root, "reindent", LATER)
    return [("files", PKG, {"ok", "unverified"})]

def j22_replace_all_partially_reverted(root, s):
    "Edit with replace_all: activeCount -> inFlight everywhere; teammate renames two occurrences back -> stale/unverified, never ok"
    src = rd(root, JS); n = src.count("activeCount")
    wr(root, JS, src.replace("activeCount", "inFlight"))
    s.tool("Edit", {"file_path": JS, "old_string": "activeCount", "new_string": "inFlight", "replace_all": True}, 1); commit(root, "rename", T(2))
    wr(root, JS, rd(root, JS).replace("inFlight", "activeCount", 2)); commit(root, "mate partial revert", LATER)
    return [("files", JS, {"stale"})]

def j23_line_extended_by_teammate(root, s):
    "Session adds 'const queue = new Queue();' variant 'const pending = new Queue();'; teammate changes it to 'new Queue({max: 5})' -> not the session's text any more: stale/unverified, never ok"
    e = apply_edit(root, JS, "const queue = new Queue();", "const pending = new Queue();\n\tconst queue = pending;")
    s.tool("Edit", e, 1); commit(root, "pending", T(2))
    sub(root, JS, "const pending = new Queue();", "const pending = new Queue({max: 5});"); commit(root, "mate", LATER)
    return [("files", JS, {"stale", "unverified"})]

def j26_identifier_renamed_longer(root, s):
    "Session adds short identifier 'isBusy' to index.d.ts; teammate renames it to 'isBusyNow' (superstring) -> stale/unverified, never ok"
    src = rd(root, DTS)
    new = "\nexport const isBusy: boolean;\n"
    s.tool("Edit", {"file_path": DTS, "old_string": "export default function pLimit", "new_string": "export const isBusy: boolean;\nexport default function pLimit"}, 1)
    wr(root, DTS, src.replace("export default function pLimit", "export const isBusy: boolean;\nexport default function pLimit", 1)); commit(root, "busy", T(2))
    wr(root, DTS, rd(root, DTS).replace("isBusy", "isBusyNow")); commit(root, "rename", LATER)
    return [("files", DTS, {"stale", "unverified"})]

def j27_run_vs_test_alias(root, s):
    "`npm run lint` failed; later `npm test` passed (different command, test includes lint but we cannot know) -> rerun"
    s.tool("Bash", {"command": "npm run lint"}, 1, "1 lint error\nnpm ERR! Lifecycle script failed\nExit code 1", True)
    s.tool("Bash", {"command": "npm test"}, 2, "ok", False)
    return [("failing", "npm run lint", {"rerun"})]

def j28_failed_cmd_printed_stack_but_ok(root, s):
    "`node -e \"try{throw new Error('x')}catch(e){console.log(e.stack)}\"` prints a stack trace but exits 0 (is_error false) -> not failing"
    s.tool("Bash", {"command": "node -e \"try{throw new Error('x')}catch(e){console.log(e.stack)}\""}, 1,
           "Error: x\n    at [eval]:1:11\n    at Script.runInThisContext (node:vm:149:12)\nExit code 1 was the old behaviour", False)
    return [("failing", "node -e", set())]

ROUND1B = [j17_tiny_bool_flip_reverted, j20_jsdoc_reindent, j21_package_json_reformatted, j22_replace_all_partially_reverted,
           j23_line_extended_by_teammate, j26_identifier_renamed_longer, j27_run_vs_test_alias, j28_failed_cmd_printed_stack_but_ok]

# ---- HOLD-OUT batch: written after reviewing round 1/1b results (no fixes were needed), different shapes ----
def h01_ts_write_then_type_tweak(root, s):
    "Session Writes a 30-line types.ts; teammate narrows ONE type annotation -> still the session's work (ok)"
    body = "".join(f"export type Job{i} = {{id: number; run: () => Promise<void>}};\n" for i in range(30))
    s.tool("Write", {"file_path": "types.ts", "content": body}, 1); wr(root, "types.ts", body); commit(root, "types", T(2))
    wr(root, "types.ts", body.replace("Job7 = {id: number", "Job7 = {id: bigint")); commit(root, "tweak", LATER)
    return [("files", "types.ts", {"ok"})]

def h02_yarn_pnpm_failures(root, s):
    "`pnpm test` and `yarn test` both failed -> both rerun"
    s.tool("Bash", {"command": "pnpm test"}, 1, "ERR_PNPM_RECURSIVE_RUN_FIRST_FAIL\nExit code 1", True)
    s.tool("Bash", {"command": "yarn test"}, 2, "error Command failed with exit code 1.\nExit code 1", True)
    return [("failing", "pnpm test", {"rerun"}), ("failing", "yarn test", {"rerun"})]

def h03_heredoc_file_write(root, s):
    "Session writes notes.js with `cat > notes.js <<EOF` (not Edit/Write); the file exists untracked -> must not be called stale/ok-wrongly: ok or unverified"
    s.tool("Bash", {"command": "cat > notes.js <<'EOF'\nexport const a = 1;\nEOF"}, 1, "")
    wr(root, "notes.js", "export const a = 1;\n")
    return [("files", "notes.js", {"ok", "unverified"})]

def h04_comment_removed_then_readded(root, s):
    "Session deletes a trailing '// eslint-disable-line promise/param-names' comment; a teammate re-adds it -> stale (or unverified), never ok"
    e = apply_edit(root, JS, " // eslint-disable-line promise/param-names", "")
    s.tool("Edit", e, 1); commit(root, "drop comment", T(2))
    sub(root, JS, "new Promise(internalResolve => {", "new Promise(internalResolve => { // eslint-disable-line promise/param-names"); commit(root, "readd", LATER)
    return [("files", JS, {"stale", "unverified"})]

def h05_blocks_content_failure(root, s):
    "tool_result content as a list of text blocks, is_error true for `node index.js` -> rerun"
    s.n += 1; i = "tb1"
    s.ev.append({"type": "assistant", "timestamp": T(1), "message": {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": "node index.js"}}]}})
    s.ev.append({"type": "user", "timestamp": T(1), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "is_error": True, "content": [{"type": "text", "text": "Exit code 1\nCannot find package 'yocto-queue'"}]}]}})
    return [("failing", "node index.js", {"rerun"})]

def h06_edit_outside_repo(root, s):
    "Edit to ~/.npmrc-like path outside the repo; must not crash, must not claim 'ok' for a file we cannot see: ok/stale/unverified all acceptable, but the claim must exist or be cleanly skipped"
    s.tool("Edit", {"file_path": "/home/dev/.npmrc", "old_string": "a=1", "new_string": "a=2"}, 1)
    e = apply_edit(root, JS, "function validateConcurrency(", "function validateConcurrencyZ(")
    s.tool("Edit", e, 2); commit(root, "z", T(3))
    return [("files", "index.js", {"ok"})]

HOLDOUT = [h01_ts_write_then_type_tweak, h02_yarn_pnpm_failures, h03_heredoc_file_write, h04_comment_removed_then_readded,
           h05_blocks_content_failure, h06_edit_outside_repo]
SCENARIOS = ROUND1 + ROUND1B + HOLDOUT


def run(tgz, verbose=False):
    rows = []
    for sc in SCENARIOS:
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "p-limit"); os.makedirs(repo)
            R.fresh_repo(tgz, repo)
            s = Sess(sc.__doc__); s.ev[0]["cwd"] = CWD
            exp = sc(repo, s)
            sp = os.path.join(d, "s.jsonl"); s.save(sp)
            claims = verify.verify(parsers.parse(sp, "claude"), repo)
            for sec, sub_, allowed in exp:
                hit = [c for c in claims if c.section == sec and sub_ in c.text]
                if not allowed:
                    r = ("PASS", "") if not hit else ("WRONG", f"should be absent, got {hit[0].status}: {hit[0].text[:60]}")
                elif not hit:
                    r = ("MISSING", "no claim for " + sub_)
                else:
                    st = hit[0].status
                    if st in allowed: r = ("PASS", st)
                    elif st == "unverified": r = ("UNHELPFUL", f"unverified, wanted {sorted(allowed)}")
                    else: r = ("WRONG", f"{st} ({hit[0].why[:70]}), wanted {sorted(allowed)}")
                rows.append((sc.__name__, *r))
            if verbose:
                for c in claims: print("   ", sc.__name__, c.section, c.status, c.text[:70], "|", c.why[:60])
    return rows


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--tgz"); ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    rows = run(fetch(a.tgz), a.v)
    for n, res, note in rows: print(f"{res:9} {n:38} {note}")
    tot = len(rows); c = lambda k: sum(r[1] == k for r in rows)
    print(f"\n{tot} checks: {c('PASS')} pass, {c('WRONG')} WRONG, {c('UNHELPFUL')} unhelpful, {c('MISSING')} missing")
    print(f"wrong-verdict rate: {c('WRONG')/tot:.0%}   (wrong+missing+unhelpful: {(tot-c('PASS'))/tot:.0%})")
    return 0 if c("WRONG") + c("MISSING") == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
