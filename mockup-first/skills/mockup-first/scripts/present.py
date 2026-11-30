#!/usr/bin/env python3
"""Write a self-contained HTML mockup outside the repo and open it cleanly.

Supports two authoring modes:
1. Freeform HTML (--stdin or --from-file): write any complete standalone HTML
   document directly.
2. Modular gallery (--spec-stdin or --spec-file): inject a JSON spec of options
   and adaptive inspection controls into assets/gallery-shell.html.

Never starts a background HTTP server, never writes inside a git repository,
and always exits immediately so agent shell tools never hang.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any


SKILL_DIR = Path(__file__).resolve().parent.parent
GALLERY_SHELL = SKILL_DIR / "assets" / "gallery-shell.html"


def _slugify(value: str, fallback: str = "mockup") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned[:64] if cleaned else fallback


def _git_root(repo: Path) -> Path | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        return None
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return Path(out).resolve() if out else None


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _resolve_cache_base(override: str | None) -> Path:
    if override:
        base = Path(override).expanduser().resolve()
        base.mkdir(parents=True, exist_ok=True)
        return base

    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    candidates = [
        (Path(xdg).expanduser() if xdg else Path.home() / ".cache") / "mockup-first",
        Path(tempfile.gettempdir()) / "mockup-first",
    ]
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / f".write-probe-{os.getpid()}"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return candidate.resolve()
        except OSError:
            continue
    raise RuntimeError("No writable cache directory available outside the repository.")


def _safe_script_json(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False)
    # Prevent closing </script> tags, HTML comments, or JS line separators inside <script>.
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _render_gallery(spec: dict[str, Any], title_override: str | None = None) -> str:
    if not GALLERY_SHELL.is_file():
        raise FileNotFoundError(f"Gallery shell template missing: {GALLERY_SHELL}")
    if title_override:
        spec = {**spec, "title": title_override}
    options = spec.get("options")
    if not isinstance(options, list) or not options:
        raise ValueError("Gallery spec must include a non-empty 'options' list.")

    # Normalize option IDs (A, B, C...) if omitted.
    normalized_options = []
    for idx, opt in enumerate(options):
        if not isinstance(opt, dict):
            raise ValueError(f"Option at index {idx} must be an object.")
        oid = str(opt.get("id") or chr(ord("A") + idx))
        name = str(opt.get("name") or f"Option {oid}")
        normalized_options.append({**opt, "id": oid, "name": name})
    spec = {**spec, "options": normalized_options}

    template = GALLERY_SHELL.read_text(encoding="utf-8")
    page_title = html.escape(str(spec.get("title") or "UI Mockup Options"), quote=True)
    rendered = template.replace("__MOCKUP_TITLE__", page_title)
    rendered = rendered.replace("__MOCKUP_SPEC_JSON__", _safe_script_json(spec))
    return rendered


def _open_in_browser(path: Path) -> tuple[bool, str]:
    if os.environ.get("CI") or os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False, "headless or remote environment detected"

    if sys.platform == "darwin":
        opener = shutil.which("open")
        if not opener:
            return False, "'open' command not found"
        cmd = [opener, str(path)]
    elif sys.platform.startswith("linux"):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return False, "no DISPLAY/WAYLAND_DISPLAY set"
        opener = shutil.which("xdg-open")
        if not opener:
            return False, "'xdg-open' command not found"
        cmd = [opener, str(path)]
    else:
        return False, f"unsupported platform: {sys.platform}"

    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True, f"launched via {Path(cmd[0]).name}"
    except OSError as exc:
        return False, f"browser launch failed: {exc}"


def _inspect_html_warnings(content: str) -> list[str]:
    warnings: list[str] = []
    if re.search(r"<script[^>]+src\s*=\s*['\"]https?://", content, re.IGNORECASE):
        warnings.append("External <script src=\"http...\"> detected; self-contained fallback HTML should avoid external CDNs.")
    if re.search(r"<link[^>]+href\s*=\s*['\"]https?://", content, re.IGNORECASE):
        warnings.append("External <link href=\"http...\"> detected; inline styles/fonts work more reliably offline over file://.")
    return warnings


def _emit(payload: dict[str, Any], exit_code: int = 0) -> int:
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write a self-contained HTML mockup outside the git repo and open it."
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--stdin", action="store_true", help="Read complete HTML from stdin")
    src.add_argument("--from-file", help="Read complete HTML from a file path")
    src.add_argument("--spec-stdin", action="store_true", help="Read gallery JSON spec from stdin")
    src.add_argument("--spec-file", help="Read gallery JSON spec from a file path")

    parser.add_argument("--repo", default=".", help="Current repository or working directory (default: .)")
    parser.add_argument("--slug", default="mockup", help="Short slug for the output filename")
    parser.add_argument("--title", default=None, help="Optional title override for gallery mode")
    parser.add_argument("--cache-dir", default=None, help="Override external output base directory")
    parser.add_argument("--no-open", action="store_true", help="Do not launch the OS browser")

    args = parser.parse_args(argv)
    repo_arg = Path(args.repo).resolve()
    git_root = _git_root(repo_arg)
    repo_label = _slugify((git_root or repo_arg).name, fallback="workspace")
    slug = _slugify(args.slug, fallback="mockup")

    try:
        if args.stdin:
            content = sys.stdin.read()
        elif args.from_file:
            content = Path(args.from_file).read_text(encoding="utf-8")
        elif args.spec_stdin:
            spec = json.loads(sys.stdin.read())
            content = _render_gallery(spec, args.title)
        else:
            spec = json.loads(Path(args.spec_file).read_text(encoding="utf-8"))
            content = _render_gallery(spec, args.title)
    except Exception as exc:
        return _emit({"ok": False, "error": f"Failed to build mockup HTML: {exc}"}, 2)

    if not content.strip():
        return _emit({"ok": False, "error": "Mockup HTML content is empty."}, 2)

    try:
        cache_base = _resolve_cache_base(args.cache_dir)
    except Exception as exc:
        return _emit({"ok": False, "error": str(exc)}, 2)

    if git_root is not None and _is_inside(cache_base, git_root):
        return _emit(
            {
                "ok": False,
                "error": f"Refusing to write mockup inside git repository ({git_root}). Choose an external cache dir.",
            },
            2,
        )

    out_dir = cache_base / repo_label
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"{stamp}-{slug}.html"

    # Atomic write in target directory.
    fd, tmp_name = tempfile.mkstemp(prefix=".mockup-", suffix=".tmp", dir=str(out_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, out_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    opened = False
    open_reason = "skipped (--no-open)"
    if not args.no_open:
        opened, open_reason = _open_in_browser(out_path)

    file_url = out_path.as_uri()
    osc8 = f"\x1b]8;;{file_url}\x1b\\{file_url}\x1b]8;;\x1b\\"
    warnings = _inspect_html_warnings(content)

    payload: dict[str, Any] = {
        "ok": True,
        "path": str(out_path),
        "file_url": file_url,
        "osc8_link": osc8,
        "bytes": out_path.stat().st_size,
        "opened": opened,
        "open_reason": open_reason,
    }
    if warnings:
        payload["warnings"] = warnings
    return _emit(payload, 0)


if __name__ == "__main__":
    raise SystemExit(main())
