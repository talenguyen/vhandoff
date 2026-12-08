# vhandoff

**Verified session handoff.** A normal handoff summary tells the next agent what the last one *said* it did. `vhandoff` checks those claims against the real git repo and marks each one `ok`, `STALE`, `RE-RUN` or `unverified`.

Use it after context compaction, after an interruption, or when moving work between agents.

## Try it in under a minute

```bash
pipx install git+https://github.com/talenguyen/vhandoff     # the hooks below need `vhandoff` on your PATH
cd your-repo
vhandoff            # newest Claude Code or Codex session for this repo
vhandoff path/to/session.jsonl --repo .
```

No install? From a clone: `python3 -m vhandoff session.jsonl --repo .`. To see it on synthetic data: `python3 demo.py`.

## What it checks

| Claim in the session | Check against the repo |
|---|---|
| "I edited `config.py`" | every Edit/Write/MultiEdit (Claude) or apply_patch (Codex) is still in the file (whitespace-insensitive; multi-line edits need ~70% of lines) |
| Open TODO items | the referenced file exists and still has TODO/FIXME markers (heuristic) |
| A command failed | marked RE-RUN; old output is never trusted |
| (drift) | commits landed after the session ended, excluding the session's own commits; uncommitted changes the session did not make |
| Decisions, failed approaches, next steps | `unverified`: transcript prose cannot be checked |

Sample output: [sample-output.txt](sample-output.txt).

## Automatic: Claude Code hooks

```bash
vhandoff install            # adds PreCompact + SessionStart hooks to ~/.claude/settings.json
vhandoff install --scope project --dry-run   # or .claude/settings.json; --dry-run prints, writes nothing
vhandoff uninstall          # removes only vhandoff's entries
```

- **PreCompact**: when Claude Code compacts (auto or `/compact`), vhandoff verifies the session against the repo and stores the brief in `~/.vhandoff/briefs/`.
- **SessionStart** (`compact`, `resume`, `startup`, `clear`): vhandoff re-verifies *now*, because the repo may have changed during the session, and injects the brief (max 8000 chars) as context. `startup`/`clear` only use a brief younger than 24 h from a different session.
- Hooks never block or break a session: errors are swallowed, exit code is always 0. If the transcript is gone, the stored brief is injected and labelled stale.
- `install` merges into existing settings (other hooks and keys are kept), is idempotent, and leaves a `.vhandoff.bak` copy.

See it work in 10 seconds without touching your config: `python3 demo_hooks.py` ([sample output](sample-hooks-output.txt)).

## Claude Code skill

From a clone (the skill is not in the wheel), copy `skill/vhandoff` to `~/.claude/skills/vhandoff` so Claude runs the check before resuming work.

## Limits (read these)

- Claude Code and Codex CLI sessions. Both formats are undocumented and drift between versions: record types the parser does not know are skipped and summarised in one stderr line (`N of M records ... types`); `vhandoff --census` prints record-type counts only (no content, no paths) so a gap can be reported without sharing a session, resumed-session duplicates are dropped. Codex is covered for v0.100-style, v0.118+ and bare-item rollouts from synthetic fixtures only; no real rollout has been tried yet.
- Very short edits (under 12 characters) are reported `unverified` unless they are absent from the file.
- The TODO check is a heuristic. Decisions and failed approaches can never be verified.
- The hooks are written against the public hook docs (stdin JSON: `transcript_path`, `cwd`, `source`; stdout `additionalContext`) and tested with simulated events, not yet inside a live Claude Code run. Tested on synthetic sessions so far, not yet on a wide range of real ones. Please open an issue with a redacted session that breaks it.
- Python 3.9+, standard library only.

## Develop

```bash
python3 -m unittest discover -s tests
```

MIT licensed.
