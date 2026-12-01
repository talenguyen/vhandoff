"""Backwards-compatible entry point: parse() auto-detects Claude Code or Codex."""
from .model import Session, Edit, Command  # noqa: F401
from .parsers import parse, detect  # noqa: F401
