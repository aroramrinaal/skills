"""The one exception the CLI turns into a clean `error: ...` message."""

from __future__ import annotations

class TakeoutError(Exception):
    """User-facing failure with a clear message."""
