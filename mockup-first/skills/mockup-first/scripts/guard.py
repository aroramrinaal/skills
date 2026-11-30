#!/usr/bin/env python3
"""Deterministic repository guard for mockup-first.

Captures a full git working-tree fingerprint (HEAD, staged/unstaged diffs, and
untracked file contents) before a mockup round and verifies zero drift after it.
Works identically on clean and already-dirty branches.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def _run_git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def _git_root(repo: Path) -> Path | None:
    proc = _run_git(repo, ["rev-parse", "--show-toplevel"])
    if proc.returncode != 0:
        return None
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return Path(out).resolve() if out else None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    if path.is_symlink():
        h.update(b"symlink:")
        h.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
        return h.hexdigest()
    if not path.is_file():
        return "non-regular"
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _parse_porcelain_z(raw: bytes) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    parts = raw.split(b"\x00")
    i = 0
    while i < len(parts):
        item = parts[i]
        i += 1
        if not item:
            continue
        decoded = item.decode("utf-8", errors="surrogateescape")
        if len(decoded) < 4:
            continue
        code = decoded[:2]
        path = decoded[3:]
        entry: dict[str, str] = {"code": code, "path": path}
        # Renames/copies emit an extra NUL-terminated original path.
        if code[0] in ("R", "C") or code[1] in ("R", "C"):
            if i < len(parts):
                entry["orig_path"] = parts[i].decode("utf-8", errors="surrogateescape")
                i += 1
        entries.append(entry)
    return entries


def _fingerprint(root: Path) -> dict[str, Any]:
    head_proc = _run_git(root, ["rev-parse", "--verify", "HEAD"])
    head = (
        head_proc.stdout.decode("utf-8", errors="replace").strip()
        if head_proc.returncode == 0
        else "UNBORN"
    )

    status_proc = _run_git(root, ["status", "--porcelain=v1", "-z", "-uall"])
    if status_proc.returncode != 0:
        raise RuntimeError(status_proc.stderr.decode("utf-8", errors="replace").strip())
    entries = _parse_porcelain_z(status_proc.stdout)

    diff_unstaged = _run_git(root, ["diff", "--binary"]).stdout
    diff_staged = _run_git(root, ["diff", "--cached", "--binary"]).stdout

    untracked_hashes: dict[str, str] = {}
    for entry in entries:
        if entry["code"] == "??":
            rel = entry["path"]
            untracked_hashes[rel] = _sha256_file(root / rel)

    return {
        "repo": str(root),
        "head": head,
        "status": entries,
        "diff_unstaged_sha256": _sha256_bytes(diff_unstaged),
        "diff_staged_sha256": _sha256_bytes(diff_staged),
        "untracked_hashes": untracked_hashes,
        "dirty_baseline": bool(entries),
    }


def _snapshot_path(root: Path, token: str, state_dir: Path | None = None) -> Path:
    base = state_dir if state_dir is not None else Path(tempfile.gettempdir()) / "mockup-first-guards"
    base.mkdir(parents=True, exist_ok=True)
    safe_token = re.sub(r"[^a-zA-Z0-9._-]+", "-", token).strip("-") or "default"
    repo_hash = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:12]
    return base / f"{repo_hash}-{safe_token}.json"


def _emit(payload: dict[str, Any], exit_code: int = 0) -> int:
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return exit_code


def _diff_fingerprints(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    changes: list[str] = []
    if before["head"] != after["head"]:
        changes.append(f"HEAD changed: {before['head']} -> {after['head']}")

    before_status = {(e["code"], e["path"], e.get("orig_path", "")) for e in before["status"]}
    after_status = {(e["code"], e["path"], e.get("orig_path", "")) for e in after["status"]}

    for code, path, _ in sorted(after_status - before_status):
        changes.append(f"new status entry [{code.strip() or '??'}] {path}")
    for code, path, _ in sorted(before_status - after_status):
        changes.append(f"removed status entry [{code.strip() or '??'}] {path}")

    if before["diff_unstaged_sha256"] != after["diff_unstaged_sha256"]:
        changes.append("unstaged working-tree diff changed")
    if before["diff_staged_sha256"] != after["diff_staged_sha256"]:
        changes.append("staged index diff changed")

    before_untracked = before.get("untracked_hashes", {})
    after_untracked = after.get("untracked_hashes", {})
    for path in sorted(set(before_untracked) | set(after_untracked)):
        if before_untracked.get(path) != after_untracked.get(path):
            if path not in before_untracked:
                changes.append(f"untracked file added: {path}")
            elif path not in after_untracked:
                changes.append(f"untracked file removed: {path}")
            else:
                changes.append(f"untracked file modified: {path}")

    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Snapshot and verify zero git working-tree changes.")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("snapshot", "verify", "clean"):
        p = sub.add_parser(name)
        p.add_argument("--repo", default=".", help="Path inside the target repository (default: .)")
        p.add_argument("--token", default="default", help="Session or mockup slug token")
        p.add_argument("--state-dir", default=None, help="Override snapshot directory (optional)")

    args = parser.parse_args(argv)
    repo_arg = Path(args.repo).resolve()
    state_dir = Path(args.state_dir).resolve() if args.state_dir else None

    root = _git_root(repo_arg)
    if root is None:
        return _emit(
            {
                "ok": True,
                "git": False,
                "skipped": True,
                "reason": "Target path is not inside a git repository.",
                "path": str(repo_arg),
            },
            0,
        )

    snap_file = _snapshot_path(root, args.token, state_dir)

    if args.command == "clean":
        removed = False
        if snap_file.exists():
            snap_file.unlink()
            removed = True
        return _emit({"ok": True, "removed": removed, "snapshot": str(snap_file)}, 0)

    if args.command == "snapshot":
        fp = _fingerprint(root)
        tmp = snap_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(fp, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, snap_file)
        return _emit(
            {
                "ok": True,
                "git": True,
                "action": "snapshot",
                "repo": str(root),
                "head": fp["head"],
                "dirty_baseline": fp["dirty_baseline"],
                "snapshot": str(snap_file),
            },
            0,
        )

    # verify
    if not snap_file.exists():
        return _emit(
            {
                "ok": False,
                "git": True,
                "action": "verify",
                "error": f"No snapshot found for token '{args.token}'. Run 'snapshot' first.",
                "snapshot": str(snap_file),
            },
            2,
        )

    before = json.loads(snap_file.read_text(encoding="utf-8"))
    after = _fingerprint(root)
    changes = _diff_fingerprints(before, after)

    if not changes:
        return _emit(
            {
                "ok": True,
                "git": True,
                "action": "verify",
                "unchanged": True,
                "repo": str(root),
                "dirty_baseline": before["dirty_baseline"],
            },
            0,
        )

    return _emit(
        {
            "ok": False,
            "git": True,
            "action": "verify",
            "unchanged": False,
            "repo": str(root),
            "changes": changes,
        },
        1,
    )


if __name__ == "__main__":
    raise SystemExit(main())
