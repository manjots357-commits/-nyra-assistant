"""
Logging setup for CYBER AI.

- Writes to logs/cyber-ai.log (rotating) and stdout.
- Redacts anything that looks like a secret/API key/token before it ever
  reaches a log line, per the security requirements (never log secrets).
"""
from __future__ import annotations

import logging
import sys
import re
from logging.handlers import RotatingFileHandler

from app.core.config import settings

_SECRET_PATTERNS = [
    re.compile(r"(api[_-]?key\s*[:=]\s*)([^\s\"']+)", re.IGNORECASE),
    re.compile(r"(token\s*[:=]\s*)([^\s\"']+)", re.IGNORECASE),
    re.compile(r"(password\s*[:=]\s*)([^\s\"']+)", re.IGNORECASE),
    re.compile(r"(secret\s*[:=]\s*)([^\s\"']+)", re.IGNORECASE),
]


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        redacted = msg
        for pattern in _SECRET_PATTERNS:
            redacted = pattern.sub(r"\1***REDACTED***", redacted)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


class SafeRotatingFileHandler(RotatingFileHandler):
    def doRollover(self):
        try:
            super().doRollover()
        except PermissionError:
            # On Windows, open file descriptors from concurrent processes/tests
            # can prevent renaming during rollover. Continue writing rather than crashing.
            pass


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger  # already configured (avoid duplicate handlers)

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = SafeRotatingFileHandler(
        settings.logs_dir / "cyber-ai.log",
        maxBytes=2_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(RedactingFilter())

    # Windows consoles default to cp1252, which cannot encode Gurmukhi and
    # printed "--- Logging error ---"; write UTF-8 and never raise on it.
    _stream = sys.stderr
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    console_handler = logging.StreamHandler(_stream)
    console_handler.setFormatter(fmt)
    console_handler.addFilter(RedactingFilter())

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.propagate = False
    return logger
