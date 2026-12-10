"""How a worker session is named: the run's short name, the session title and its `--tag` labels."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path


NAME_LIMIT = 48
TITLE_LIMIT = 100  # mca refuses a longer --title
TAG_LIMIT = 32
TAG_VALUE_LIMIT = 256
TAG_KEY_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
# The labels the relay sets. mca reads them to show who started a session, so a user's label never
# stands in for one, even when the relay has no value for it.
OWN_TAGS = ("launcher", "host", "host_session", "role", "run", "task")


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def clean_name(text):
    """One short line without control characters, or None when nothing is left."""
    if not isinstance(text, str):
        return None
    kept = (" " if c.isspace() else c for c in text
            if c.isspace() or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    return shorten(" ".join("".join(kept).split()), NAME_LIMIT) or None


def run_name(given, previous, worktree):
    """--name, else the name of the run being resumed, else the worktree's name."""
    branch = (worktree or {}).get("branch") or ""
    return (clean_name(given) or clean_name((previous or {}).get("name"))
            or clean_name(branch.removeprefix("crew/")))


def session_title(record):
    """`mca-crew <host> · <mode> <name> · <run suffix>`, without the parts that are unknown."""
    host, name, mode = (record.get("host") or {}).get("agent"), record.get("name"), record["mode"]
    start = f"mca-crew {host} · {mode}" if host else f"mca-crew · {mode}"
    end = f" · {record['run_id'][-4:]}"
    if name:
        start += " " + shorten(name, TITLE_LIMIT - len(start) - len(end) - 1)
    return start + end


def _valid_value(value):
    """Whether mca takes this label value. It counts UTF-16 units, as JavaScript does."""
    try:
        size = len(value.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        return False
    return size <= TAG_VALUE_LIMIT and not re.search(r"[\x00-\x1f\x7f]", value)


def user_tags(config_path):
    """The user's own labels, which --tag would replace: MCA_TAGS, else the config's `headless.tags`.

    Best effort: an unreadable config or an invalid label is skipped, never a reason to fail the run.
    """
    text = (os.environ.get("MCA_TAGS") or "").strip()
    if text:
        pairs = [(key, value) for key, sep, value in (item.partition("=") for item in text.split(",")) if sep]
    else:
        try:
            config = json.loads(Path(config_path).read_text(encoding="utf-8"))
            pairs = list(config["headless"]["tags"].items())
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return {}
    tags = {}
    for key, value in pairs:
        if isinstance(value, str) and TAG_KEY_RE.fullmatch(key.strip()) and _valid_value(value.strip()):
            tags[key.strip()] = value.strip()
    return tags


def session_tags(record, info):
    """The labels for a new session, as `key=value`: the relay's, then as many of the user's as fit."""
    host = record.get("host") or {}
    values = ("mca-crew", host.get("agent"), host.get("session_id"), record["mode"], record["run_id"],
              record.get("name"))
    tags = {key: value for key, value in zip(OWN_TAGS, values) if value and _valid_value(value)}
    for key, value in user_tags(record["request"]["config"] or info.get("config_path")).items():
        if key not in OWN_TAGS and len(tags) < TAG_LIMIT:
            tags[key] = value
    return [f"{key}={value}" for key, value in tags.items()]
