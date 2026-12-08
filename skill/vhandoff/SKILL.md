---
name: vhandoff
description: Build a verified handoff brief before resuming work after compaction, an interruption or an agent switch. Checks the previous session's claims (edits, TODOs, failing commands) against the real git repo.
---

# Verified handoff

Use this when resuming work in a repo where a previous Claude Code session left unfinished work, or after context was compacted.

1. Run `vhandoff --repo .` in the repo root (install once with `pipx install git+https://github.com/talenguyen/vhandoff`). It reads the newest session for this repo.
2. Read the brief. Trust `[ok]` lines. Re-check `[STALE]` and `[RE-RUN]` lines yourself before relying on them. `[unverified]` lines are the previous agent's word only (decisions, failed approaches, next steps).
3. Re-run each `[RE-RUN]` command now; never trust the old output.
4. Tell the user what changed since the session (drift section) before continuing.

If `vhandoff` is not installed or no session is found, say so and fall back to `git log` and `git status`. Do not invent a brief.

If the vhandoff hooks are installed (`vhandoff install`), a re-verified brief is already injected at session start after compaction; use it instead of running the command.
