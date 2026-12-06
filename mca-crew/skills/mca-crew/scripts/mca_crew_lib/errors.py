"""Exceptions that end a relay command."""

from __future__ import annotations


class Fail(Exception):
    """Stops a command: prints {"status", "error"} as JSON and exits with `code`."""

    def __init__(self, message, code=2, status="usage_error"):
        super().__init__(message)
        self.code = code
        self.status = status


class Interrupted(Exception):
    pass
