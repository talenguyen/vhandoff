import argparse
import glob
import os
import re
import sys
from . import __version__, parsers, verify, render
from .model import read_jsonl


def find_latest_session(repo, home=None):
    """Newest Claude Code session JSONL for a repo: ~/.claude/projects/<path with / and . as ->/*.jsonl"""
    home = home or os.path.expanduser("~")
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(repo))
    files = glob.glob(os.path.join(home, ".claude", "projects", slug, "*.jsonl"))
    return max(files, key=os.path.getmtime) if files else None


def find_latest_codex_session(repo, home=None):
    """Newest Codex rollout whose session_meta cwd is this repo: ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl"""
    home = home or os.path.expanduser("~")
    want = os.path.realpath(repo)
    files = sorted(glob.glob(os.path.join(home, ".codex", "sessions", "*", "*", "*", "rollout-*.jsonl")),
                   key=os.path.getmtime, reverse=True)
    for f in files[:200]:
        for i, ev in enumerate(read_jsonl(f)):
            p = ev.get("payload") if isinstance(ev.get("payload"), dict) else ev
            cwd = p.get("cwd")
            if cwd:
                if os.path.realpath(cwd) == want:
                    return f
                break
            if i > 5:
                break
    return None


def find_latest_any(repo, home=None):
    """Newest session for the repo across Claude Code and Codex."""
    found = [f for f in (find_latest_session(repo, home), find_latest_codex_session(repo, home)) if f]
    return max(found, key=os.path.getmtime) if found else None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["hook"]:
        from . import hooks
        return hooks.run_hook(argv[1] if len(argv) > 1 else "")
    if argv[:1] in (["install"], ["uninstall"]):
        from . import hooks
        ip = argparse.ArgumentParser(prog="vhandoff " + argv[0], description="Add/remove the vhandoff Claude Code hooks (PreCompact, SessionStart)")
        ip.add_argument("--scope", choices=["user", "project", "local"], default="user",
                        help="user: ~/.claude/settings.json; project: .claude/settings.json; local: .claude/settings.local.json")
        ip.add_argument("--dry-run", action="store_true", help="print the resulting settings, write nothing")
        ia = ip.parse_args(argv[1:])
        return hooks.install(ia.scope, remove=argv[0] == "uninstall", dry_run=ia.dry_run)
    ap = argparse.ArgumentParser(prog="vhandoff", description="Verified handoff brief: a Claude Code or Codex session checked against the real git repo")
    ap.add_argument("jsonl", nargs="?", help="session file (default: newest session for --repo)")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", choices=sorted(parsers.PARSERS), help="force the session format (default: auto-detect)")
    ap.add_argument("--plain", action="store_true", help="print the unverified baseline summary instead")
    ap.add_argument("--census", action="store_true",
                    help="print only record-type counts for the session (no content, no paths); safe to paste in a bug report")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    path = a.jsonl or find_latest_any(a.repo)
    if not path or not os.path.isfile(path):
        sys.stderr.write("vhandoff: no session file given and none found under ~/.claude/projects or ~/.codex/sessions for this repo\n")
        return 2
    s = parsers.parse(path, a.agent)
    if a.census:
        sys.stdout.write(render.census(s))
        return 0
    if s.skipped:
        total = sum(s.types.values())
        top = ", ".join(f"{k} x{n}" for k, n in sorted(s.unknown.items(), key=lambda kv: -kv[1])[:5])
        sys.stderr.write(f"vhandoff: {s.skipped} of {total} records have types this version does not know ({top}); "
                         "they were ignored. Run `vhandoff --census` and report the counts if the brief looks incomplete\n")
    sys.stdout.write(render.plain_summary(s) if a.plain else render.render(s, verify.verify(s, a.repo)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
