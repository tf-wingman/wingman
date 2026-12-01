"""Supported coding engines; application code uses their common run contract."""
from wingman.runtimes.codex import Codex
from wingman.runtimes.opencode import OpenCode

RUNTIMES = {'codex': Codex, 'opencode': OpenCode}
