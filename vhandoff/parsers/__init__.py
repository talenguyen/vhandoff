"""Session parsers. detect() sniffs the agent from file content, parse() returns a Session."""
from ..model import read_jsonl
from . import claude, codex

PARSERS = {"claude": claude.parse, "codex": codex.parse}


def detect(path):
    """Return "claude" or "codex" from the first few recognisable lines, else None."""
    for i, ev in enumerate(read_jsonl(path)):
        if i > 40:
            break
        if ev.get("type") in ("session_meta", "turn_context", "response_item", "event_msg", "compacted"):
            return "codex"
        if "payload" in ev and "timestamp" in ev and "message" not in ev:
            return "codex"
        if "sessionId" in ev or "parentUuid" in ev or "message" in ev or ev.get("type") in ("summary", "assistant", "user"):
            return "claude"
        if ev.get("type") in ("function_call", "function_call_output", "reasoning") or "instructions" in ev:
            return "codex"  # earliest Codex rollouts: bare items, first line is session meta
    return None


def parse(path, agent=None):
    agent = agent or detect(path) or "claude"
    return PARSERS[agent](path)
