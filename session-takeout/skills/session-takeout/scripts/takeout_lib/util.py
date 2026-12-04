"""Small shared helpers: time formatting, text cleanup, JSONL/zstd reading, and SQLite snapshots."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterator

from .errors import TakeoutError

def home() -> Path:
    return Path(os.path.expanduser("~"))


def to_iso(value: Any) -> str:
    """Normalise ms/s epoch numbers or ISO-ish strings to ISO 8601 UTC."""
    if value in (None, "", 0):
        return ""
    try:
        if isinstance(value, (int, float)):
            secs = value / 1000 if value > 1e11 else value
            return dt.datetime.fromtimestamp(secs, tz=dt.timezone.utc).isoformat(timespec="seconds")
        text = str(value).strip().replace("Z", "+00:00").replace(" ", "T", 1)
        text = re.sub(r"(\.\d{6})\d+", r"\1", text)
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return str(value)


def local_display(iso: str) -> str:
    if not iso:
        return ""
    try:
        return dt.datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso


def mtime_iso(path: Path) -> str:
    try:
        return to_iso(path.stat().st_mtime)
    except OSError:
        return ""


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def pretty_json_string(value: Any) -> str:
    """Arguments often arrive as a JSON string; pretty-print when possible."""
    if isinstance(value, str):
        try:
            return json.dumps(json.loads(value), indent=2, ensure_ascii=False)
        except (ValueError, TypeError):
            return value
    return as_text(value)


def first_line(text: str, limit: int = 70) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def prompt_title(text: str, limit: int = 60) -> str:
    """Title for an untitled chat: the first sentence of its first prompt, kept short."""
    line = " ".join((text or "").split())
    match = re.match(r"(.{12,}?[.?!])(?:\s|$)", line)
    return first_line(match.group(1) if match else line, limit)


SYSTEM_REMINDER_RE = re.compile(r"<system-reminder>[\s\S]*?</system-reminder>", re.IGNORECASE)


def strip_injected(text: str) -> str:
    return SYSTEM_REMINDER_RE.sub("", text).strip()


def read_bytes_maybe_zst(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix != ".zst":
        return data
    try:  # Python 3.14+
        from compression import zstd  # type: ignore

        return zstd.decompress(data)
    except ImportError:
        pass
    exe = shutil.which("zstd")
    if not exe:
        raise TakeoutError(f"{path} is zstd-compressed; install `zstd` or use Python 3.14+ to read it.")
    proc = subprocess.run([exe, "-dc", str(path)], capture_output=True, check=False)
    if proc.returncode != 0:
        raise TakeoutError(f"zstd failed on {path}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def read_jsonl(path: Path) -> Iterator[dict]:
    for line in read_bytes_maybe_zst(path).decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            yield record


@contextlib.contextmanager
def sqlite_snapshot(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Copy db + -wal + -shm to a temp dir and open the copy (live DBs keep new rows in the WAL)."""
    if not db_path.is_file():
        raise TakeoutError(f"Database not found: {db_path}")
    tmp = Path(tempfile.mkdtemp(prefix="takeout-db-"))
    try:
        target = tmp / db_path.name
        shutil.copy2(db_path, target)
        for suffix in ("-wal", "-shm"):
            side = db_path.with_name(db_path.name + suffix)
            if side.is_file():
                shutil.copy2(side, tmp / side.name)
        conn = sqlite3.connect(str(target))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def file_contains(path: Path, needle: bytes) -> bool:
    try:
        with path.open("rb") as fh:
            return needle in fh.read()
    except OSError:
        return False


def newest_first(paths: list[Path]) -> list[Path]:
    def key(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(paths, key=key, reverse=True)
