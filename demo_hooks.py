"""Simulate Claude Code firing the two hooks, on synthetic data. Run: python3 demo_hooks.py"""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, "tests")
import fixture

d = tempfile.mkdtemp(); repo = os.path.join(d, "repo"); jl = os.path.join(d, "s.jsonl")
env = dict(os.environ, VHANDOFF_HOME=os.path.join(d, "state"))
fixture.make_repo(repo); fixture.make_session(jl)
run = lambda sub, ev: subprocess.run([sys.executable, "-m", "vhandoff", "hook", sub], input=json.dumps(ev),
                                     capture_output=True, text=True, env=env).stdout
ev = {"session_id": "s1", "transcript_path": jl, "cwd": repo}
print("1) context fills up -> PreCompact fires:  brief stored")
run("precompact", dict(ev, hook_event_name="PreCompact", trigger="auto"))
print("2) a teammate pushes while compaction runs...")
fixture.drift(repo)
print("3) SessionStart(compact) fires -> this is injected into the new context:\n")
out = json.loads(run("sessionstart", dict(ev, hook_event_name="SessionStart", source="compact")))
print(out["hookSpecificOutput"]["additionalContext"])
