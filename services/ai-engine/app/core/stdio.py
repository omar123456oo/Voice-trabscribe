"""Protect the JSON-RPC channel on stdout.

Libraries (and native code) sometimes print to stdout. That would corrupt the
protocol, so the real stdout is duplicated for protocol use and file
descriptor 1 is pointed at stderr.
"""

import os
import sys
from typing import TextIO


def protect_stdout() -> TextIO:
    """Return a UTF-8 text stream on the original stdout; redirect fd 1 and sys.stdout to stderr."""
    sys.stdout.flush()
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(proto_fd, "w", encoding="utf-8", newline="\n", buffering=1)


def utf8_stdin() -> TextIO:
    """Return stdin as UTF-8 text regardless of the OS code page (Windows)."""
    sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    return sys.stdin
