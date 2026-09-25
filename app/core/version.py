"""
Phase 13: a single source of truth for CYBER AI's version, so main.py's
startup banner, app/dashboard/server.py's FastAPI app object, and
`python main.py --version` all report the same thing instead of each
carrying (and drifting from) their own hardcoded string.

Versioning scheme: MAJOR is the highest completed roadmap phase (see
PHASES.md) -- "12.0.0" means Phases 1-12 are complete. This is a plain
tracking convention for a single-developer, source-run project, not a
semver contract with external consumers.
"""
from __future__ import annotations

__version__ = "12.0.0"
