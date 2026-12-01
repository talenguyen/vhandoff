import os, sys, tempfile
sys.path.insert(0, "tests")
import fixture
from vhandoff import session, verify, render
d = tempfile.mkdtemp(); repo = os.path.join(d, "repo"); jl = os.path.join(d, "s.jsonl")
fixture.make_repo(repo); fixture.make_session(jl); fixture.drift(repo)
s = session.parse(jl)
print("=== PLAIN SUMMARY (transcript only) ===\n" + render.plain_summary(s))
print("=== VERIFIED BRIEF (checked against repo) ===\n" + render.render(s, verify.verify(s, repo)))
