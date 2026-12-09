"""git helpers: repository root, status, the read-only fingerprint and implement worktrees."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from .constants import NAME_RE
from .errors import Fail
from .util import crew_home


def git(cwd, *args, check=True):
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True, text=True, encoding="utf-8", errors="surrogateescape", timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fail(f"could not run git: {exc}", code=1, status="error")
    if check and proc.returncode != 0:
        raise Fail(f"git {' '.join(args)} failed: {proc.stderr.strip()}", code=1, status="error")
    return proc.stdout


def git_root(cwd):
    if not shutil.which("git"):
        return None
    root = git(cwd, "rev-parse", "--show-toplevel", check=False).strip()
    return Path(root) if root else None


def git_status(root):
    """Changed paths in the working tree and index, as {path: two-letter status}."""
    out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries, parts = {}, iter(out.split("\0"))
    for item in parts:
        if len(item) < 4:
            continue
        code, path = item[:2], item[3:]
        if "R" in code or "C" in code:
            next(parts, None)  # renames and copies carry the original path next
        entries[path] = code
    return entries


def fingerprint(root):
    """Snapshot HEAD, index and contents of Git-visible paths, including clean files.

    Ignored files and changes outside this repository are deliberately out of scope.
    A submodule or unreadable path makes coverage incomplete, never 'unchanged'.
    """
    result = {"head": git(root, "rev-parse", "--verify", "HEAD", check=False).strip(),
              "ref": git(root, "symbolic-ref", "-q", "HEAD", check=False).strip(),
              "status": git_status(root), "paths": {}, "index": {}, "complete": True}
    for entry in git(root, "ls-files", "--stage", "-z").split("\0"):
        if entry:
            metadata, path = entry.split("\t", 1)
            result["index"].setdefault(path, []).append(metadata)
    paths = set(result["index"]) | set(result["status"])
    for path in sorted(paths):
        target = root / path
        try:
            if target.is_symlink():
                value = "symlink:" + os.readlink(target)
            elif target.is_file():
                digest = hashlib.sha256()
                with target.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                value = f"{target.stat().st_mode & 0o777}:{digest.hexdigest()}"
            elif not target.exists():
                value = "missing"
            else:
                value = None
                result["complete"] = False
            result["paths"][path] = value
        except OSError:
            result["paths"][path] = None
            result["complete"] = False
    return result


def create_worktree(cwd, name, base):
    if not NAME_RE.fullmatch(name):
        raise Fail("--worktree takes a short name: lowercase letters, digits, '.', '_' or '-'")
    root = git_root(cwd)
    if not root:
        raise Fail(f"implement runs need a git repository; {cwd} isn't in one")
    base_sha = git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", check=False).strip()
    if not base_sha:
        raise Fail(f"--base {base!r} isn't a commit in {root}")
    repo_key = f"{root.name}-{hashlib.sha1(str(root).encode()).hexdigest()[:8]}"
    path = crew_home() / "worktrees" / repo_key / name
    if path.exists():
        raise Fail(f"{path} already exists. To work in it, use the RUN_ID that `relay.py list` shows for it: "
                   "--resume RUN_ID continues on the same model, --reuse-worktree RUN_ID starts a fresh session "
                   "for a different model. Or pick another name")
    branch = f"crew/{name}"
    if git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).strip():
        raise Fail(f"branch {branch} already exists in {root}; pick another --worktree name")
    path.parent.mkdir(parents=True, exist_ok=True)
    git(root, "worktree", "add", "-b", branch, str(path), base_sha)
    notes = []
    if git_status(root):
        notes.append("The main checkout has uncommitted changes. The worktree starts from the base commit without them.")
    return {"repo": str(root), "path": str(path), "branch": branch, "base": base_sha}, notes
