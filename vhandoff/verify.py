"""Check each claim in a Session against the live repo. Every claim gets a status:
ok | stale | rerun | unverified. 'unverified' = transcript prose we cannot check."""
import os
import re
import subprocess
from datetime import datetime, timezone
from dataclasses import dataclass
from .model import short_cmd


@dataclass
class Claim:
    section: str
    text: str
    status: str   # ok | stale | rerun | unverified
    why: str = ""


GRACE = 120  # seconds: a final commit right at session end is still the session's own


def _parse(ts):
    d = datetime.fromisoformat(ts)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def _epoch(ts):
    try:
        return _parse(re.sub(r"\.\d+", "", ts).replace("Z", "+00:00"))  # py3.9 fromisoformat is strict
    except ValueError:
        return None


# vhandoff runs git by itself from hooks, in whatever repo a session is in: keep repo config from making git run
# programs (fsmonitor, hooks, external diff) and from writing lock files while it only reads.
GIT_SAFE = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false",
            "-c", "diff.external=", "-c", "protocol.allow=never", "-c", "core.attributesFile=/dev/null",
            "-c", "log.showSignature=false", "-c", "status.renames=false", "--no-optional-locks"]
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
# Attributes are read from the empty tree (git >= 2.40), so a repo's own .gitattributes cannot point git status at a
# clean/smudge filter or textconv program defined in a repo-local .git/config (a repo shared with its .git folder).
SAFE_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ATTR_NOSYSTEM": "1", "GIT_ATTR_SOURCE": EMPTY_TREE}


def _git(root, *a):
    try:
        env = {**os.environ, **SAFE_ENV}
        r = subprocess.run(["git", *GIT_SAFE, "-C", root, *a], capture_output=True, text=True, timeout=20, env=env)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def _rel(root, p):
    if not os.path.isabs(p):
        return p
    r = os.path.relpath(p, root)
    if r.startswith(".."):
        # same place through a symlink (macOS /tmp -> /private/tmp)?
        r = os.path.relpath(os.path.realpath(p), os.path.realpath(root))
    return p if r.startswith("..") else r   # outside the repo: keep the absolute path


def _abs(root, p):
    return p if os.path.isabs(p) else os.path.join(root, p)


def _read(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _norm(t):
    return re.sub(r"[ \t]+", " ", t.replace("\r\n", "\n")).strip()


def edit_state(e, body):
    """Return (state, detail). state: present | gone | weak.
    Whitespace-insensitive. Multi-line text must be mostly present line by line;
    tiny snippets are only trusted when the replaced text is gone."""
    new, old, nb = _norm(e.new_text), _norm(e.old_text), _norm(body)
    if e.replace_all and new and old and old not in new:
        # every occurrence of `old` was replaced; if it is whole-token present again, part of the edit was undone
        n = len(re.findall(r"(?<![\w.])" + re.escape(old) + r"(?![\w.])", nb))
        if n:
            return ("gone", f"replace_all left or restored {n} occurrence(s) of {old[:40]!r}")
    if not new:
        # deletion edit: ok if the old text is gone
        if old and len(old) >= 8:
            return ("gone", "deleted text is back: " + old.splitlines()[0][:50]) if old in nb else ("present", "")
        return ("weak", "empty edit")
    if new in nb:
        if len(new) >= 20:
            return ("present", "")
        # short snippet: only meaningful if it occurs exactly once as a whole token
        n = len(re.findall(r"(?<![\w.])" + re.escape(new) + r"(?![\w.])", nb))
        if n == 1 and not (old and len(old) >= 6 and old in nb):
            return ("present", "")
        return ("weak", repr(new[:30]) + " is short and occurs " + (f"{n} times" if n else "only inside longer tokens"))
    sq = lambda t: re.sub(r"\s+", "", t)
    if len(sq(new)) >= 20 and sq(new) in sq(body):
        return ("present", "")   # same code, re-wrapped by a formatter
    lines = [l.strip() for l in new.splitlines() if len(l.strip()) >= 3]
    if len(lines) >= 2:
        have = sum(1 for l in lines if _norm(l) in nb)
        if have / len(lines) >= 0.7:
            return ("present", "")
        return ("gone", f"only {have}/{len(lines)} lines remain")
    if len(new) < 12 and old and len(old) >= 8 and old in nb and old not in new:
        return ("gone", "old text is back: " + old[:50])
    return ("gone", repr(new[:50]))


def _superseded(es, i):
    """An earlier edit is overwritten by the session itself if a later edit rewrote the file (Write)
    or replaced text that contained this edit's result."""
    nt = _norm(es[i].new_text)
    for l in es[i + 1:]:
        if l.tool == "Write" or (nt and nt in _norm(l.old_text)):
            return True
    return False


def _localize(root, cwd, p):
    """Session paths are often absolute under the original checkout; rebase onto this repo."""
    if os.path.isabs(p) and not os.path.exists(p) and cwd:
        c = cwd.rstrip("/") + "/"
        if p.startswith(c):
            return p[len(c):]
    return p


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?(?:\n\s*\2\s*(?=\n|$)|\Z)", re.S)
_REDIR = re.compile(r"""(?P<q>"[^"]*"|'[^']*')|>>?\s*(?:"(?P<d>[^"]+)"|'(?P<s>[^']+)'|(?P<u>[^\s&|;<>()"']+))""")


def bash_writes(cmd):
    """Files a Bash command writes via `> f`, `>> f`, `tee f` or `sed -i ... f`. Best effort; heredoc bodies and
    quoted strings are skipped so `=>`, `a > b` in code do not count."""
    c = _HEREDOC.sub(" ", cmd)
    out = []
    for m in _REDIR.finditer(c):
        if m.group("q"):
            continue
        if m.start() and c[m.start() - 1] in "0123456789&=>-|":
            continue
        out.append(m.group("d") or m.group("s") or m.group("u"))
    for m in re.finditer(r"\btee\s+(?:-a\s+)?([^\s&|;<>()\"']+)", c):
        out.append(m.group(1))
    for seg in re.split(r"[|;&]+", c):
        if re.search(r"\bsed\s+(?:-\S+\s+)*-\S*i", seg):
            last = seg.split()[-1] if seg.split() else ""
            if last and not last.startswith(("-", "s/", "'", '"')):
                out.append(last)
    return [o for o in dict.fromkeys(out) if not o.startswith(("/dev/", "&", "$")) and o not in ("-",)]


def verify(s, root):
    for e in s.edits:
        e.path = _localize(root, s.cwd, e.path)
    claims = []
    by_file = {}
    for e in s.edits:
        by_file.setdefault(e.path, []).append(e)
    seen = {p: es[-1] for p, es in by_file.items()}
    dirty = _git(root, "status", "--porcelain")
    dirty_paths = {l[3:].strip() for l in (dirty or "").splitlines()}
    for path, es in by_file.items():
        rel, full = _rel(root, path), _abs(root, path)
        body = _read(full)
        if es[-1].tool == "Delete":
            claims.append(Claim("files", rel, "ok" if body is None else "stale",
                                "deleted, still gone" if body is None else "session deleted it but it exists again"))
            continue
        if os.path.isabs(rel):
            claims.append(Claim("files", rel, "unverified", "outside this repo, not checked"))
            continue
        if body is None:
            claims.append(Claim("files", rel, "stale", "file no longer exists (deleted or renamed)"))
            continue
        res = [edit_state(e, body) for i, e in enumerate(es) if not _superseded(es, i)]
        es = [e for i, e in enumerate(es) if not _superseded(es, i)]
        gone = [r for r in res if r[0] == "gone"]
        weak = [r for r in res if r[0] == "weak"]
        if gone:
            claims.append(Claim("files", rel, "stale", f"{len(gone)} of {len(es)} edit(s) no longer in the file: {gone[0][1]}"))
        elif weak:
            claims.append(Claim("files", rel, "unverified", f"edit too small to check reliably: {weak[0][1]}"))
        else:
            where = "uncommitted" if rel in dirty_paths else "committed"
            claims.append(Claim("files", rel, "ok", f"{len(es)} edit(s) still present, {where}"))
    # files written through Bash (heredoc, redirect, tee, sed -i): the content is not tracked, say so
    bash_files = {}
    for c in s.commands:
        for w in bash_writes(c.cmd):
            w = _localize(root, s.cwd, w)
            if w not in by_file:
                bash_files[w] = c
    for w in bash_files:
        rel, full = _rel(root, w), _abs(root, w)
        if os.path.isabs(rel):
            continue
        state = "exists now" if os.path.exists(full) else "does not exist now (deleted, moved or never created)"
        claims.append(Claim("files", rel, "unverified", f"written by a Bash command (content not tracked); {state}"))
    # todos
    for t in s.todos:
        if t.get("status") == "completed":
            continue
        text = t.get("content", "")
        status, why = "unverified", "no checkable reference in the TODO text"
        for m in re.findall(r"[\w./-]+\.\w{1,5}", text):
            full = _abs(root, m)
            creating = re.search(r"\b(creat\w*|add|new file)\b", text.lower())
            if os.path.exists(full):
                body = _read(full) or ""
                if creating:
                    status, why = "stale", f"{m} exists now (someone created it): the TODO may be done"
                elif re.search(r"\b(todo|fixme|stub|implement\w*|fix)\b", text.lower()):
                    if re.search(r"TODO|FIXME|NotImplemented", body):
                        status, why = "ok", f"{m} still contains a TODO/FIXME/NotImplemented marker"
                    else:
                        status, why = "unverified", f"{m} exists and has no TODO/FIXME markers left; that does not prove the TODO is done"
                else:
                    status, why = "unverified", f"{m} exists; whether the TODO is done cannot be told from the file"
                break
            elif creating:
                status, why = "ok", f"{m} still does not exist"
                break
        claims.append(Claim("todos", f"[{t.get('status')}] {text}", status, why))
    # failed commands: flag for re-run, never trust the old output
    last_by_cmd = {}
    for c in s.commands:
        last_by_cmd[c.cmd] = c
    for c in last_by_cmd.values():
        if c.failed:
            claims.append(Claim("failing", short_cmd(c.cmd), "rerun", "failed in session; output may be outdated: " + (c.output.strip().splitlines() or [""])[-1][:100]))
    # drift: commits made after the session ended (the session's own commits do not count)
    if s.last_ts:
        log = _git(root, "log", "--pretty=%h|%ct|%s")
        own = [c.cmd for c in s.commands if "git commit" in c.cmd]
        end = _epoch(s.last_ts)
        n = []
        for l in (log or "").splitlines():
            h, ct, subj = (l.split("|", 2) + ["", ""])[:3]
            if not ct.isdigit() or end is None or int(ct) <= end + GRACE:
                continue
            if any(subj and subj in c for c in own):
                continue
            n.append(f"{h} {subj}")
        if n:
            claims.append(Claim("drift", f"{len(n)} commit(s) landed after the session ended", "stale",
                                "; ".join(n[:3])))
    # files changed in repo but never touched by the session
    touched = {_rel(root, p) for p in seen} | {_rel(root, w) for w in bash_files}
    extra = sorted(p for p in dirty_paths if p not in touched)
    if extra:
        claims.append(Claim("drift", "uncommitted changes the session did not make: " + ", ".join(extra[:5]),
                            "stale", "someone/something else edited the tree since"))
    # transcript prose
    for kind, text in s.notes:
        claims.append(Claim(kind, text, "unverified", "from transcript prose, cannot be checked"))
    return claims
